// Exam Guard - monitoring client (Milestone 2, frontend).
//
// Everything the student's browser reports during an exam goes through here:
//   - exam sessions and monitoring consent
//   - the event log (face states, browser activity, interaction)
//   - the live webcam frame stream to the backend (WebSocket)
//   - browser activity tracking (tab switch, focus loss, fullscreen, copy/paste)
//
// Talks to the team's FastAPI backend (backend/monitoring.py, backend/face_ws.py);
// see MONITORING_API.md. Everything is also kept in localStorage, so the app
// keeps working when the backend is not running.

(function () {

    const API = (typeof API_BASE !== "undefined")
        ? API_BASE
        : "http://" + window.location.hostname + ":8000";

    const WS_BASE = API.replace(/^http/, "ws");

    const KEYS = {
        session: "egSession",        // sessionStorage: the current attempt
        sessions: "egSessions",      // localStorage: all attempts (fallback store)
        events: "egEvents",          // localStorage: all events (fallback store)
        consents: "egConsents"       // localStorage: consent records (fallback store)
    };

    const MAX_LOCAL_EVENTS = 5000;

    // Tunable settings. Thresholds for *alerts* live in the backend rule engine;
    // these only control what the browser sends.
    const config = {
        consentVersion: "2026-12-v1",
        frameRate: 2,            // frames per second sent to the backend
        frameWidth: 320,         // frames are downscaled to this width
        jpegQuality: 0.6,
        idleAfterMs: 120000,     // no mouse/keyboard input for this long = "inactive"
        defaultMaxWarnings: 3,   // auto-submit after this many warnings (exam.maxWarnings overrides; 0 = off)
        faceWarnAfterMs: 4000,   // face problems only count as a warning after lasting this long
        healthTimeoutMs: 2500
    };

    // Event catalogue: label shown to examiners and an indicative severity.
    const EVENT_TYPES = {
        face_absent:      { label: "Face not visible",        severity: "high" },
        multiple_faces:   { label: "Multiple faces",          severity: "high" },
        looking_away:     { label: "Looking away",            severity: "medium" },
        head_tilt:        { label: "Head tilted",             severity: "medium" },
        camera_off:       { label: "Camera stopped",          severity: "high" },
        tab_hidden:       { label: "Switched tab / minimised", severity: "high" },
        tab_switch:       { label: "Switched tab / minimised", severity: "high" },
        alert:            { label: "Rule alert",              severity: "high" },
        tab_visible:      { label: "Returned to exam tab",    severity: "info" },
        window_blur:      { label: "Left exam window",        severity: "medium" },
        window_focus:     { label: "Returned to exam window", severity: "info" },
        fullscreen_exit:  { label: "Exited full screen",      severity: "medium" },
        copy:             { label: "Copy attempt",            severity: "medium" },
        cut:              { label: "Cut attempt",             severity: "medium" },
        paste:            { label: "Paste attempt",           severity: "medium" },
        right_click:      { label: "Right-click",             severity: "low" },
        blocked_shortcut: { label: "Blocked shortcut",        severity: "low" },
        inactive:         { label: "No activity",             severity: "low" },
        consent_given:    { label: "Consent given",           severity: "info" },
        consent_declined: { label: "Consent declined",        severity: "info" },
        exam_started:     { label: "Exam started",            severity: "info" },
        exam_submitted:   { label: "Exam submitted",          severity: "info" },
        exam_terminated:  { label: "Auto-submitted: warning limit reached", severity: "high" },
        stream_connected: { label: "Live stream connected",   severity: "info" },
        stream_lost:      { label: "Live stream lost",        severity: "low" }
    };

    const SEVERITY_WEIGHT = { high: 3, medium: 2, low: 1, info: 0 };


    // ------------------------------------------------------------
    // Small helpers
    // ------------------------------------------------------------

    function uuid() {
        if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
        return "s-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
    }

    function nowIso() {
        return new Date().toISOString();
    }

    function readJson(storage, key, fallback) {
        try {
            const raw = storage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (e) {
            return fallback;
        }
    }

    function writeJson(storage, key, value) {
        try {
            storage.setItem(key, JSON.stringify(value));
        } catch (e) {
            console.warn("Exam Guard: could not save " + key, e);
        }
    }

    function token() {
        return sessionStorage.getItem("accessToken") || "";
    }

    function studentName() {
        return sessionStorage.getItem("username") || "student";
    }

    // One-time update: exams saved with the old default limit (5 warnings)
    // move to the new default (3). Runs once per browser.
    (function updateOldWarningLimits() {
        try {
            if (localStorage.getItem("egWarningLimitV3")) return;
            const exams = readJson(localStorage, "examinations", []);
            let changed = false;
            exams.forEach(function (exam) {
                if (exam && Number(exam.maxWarnings) === 5) {
                    exam.maxWarnings = 3;
                    changed = true;
                }
            });
            if (changed) writeJson(localStorage, "examinations", exams);
            localStorage.setItem("egWarningLimitV3", "1");
        } catch (e) { /* storage unavailable: nothing to update */ }
    })();


    // ------------------------------------------------------------
    // Backend access (with automatic local fallback)
    // ------------------------------------------------------------

    let backendCheck = null;

    // Asks the backend once per page whether the monitoring API exists.
    function backendAvailable() {
        if (backendCheck) return backendCheck;

        const controller = window.AbortController ? new AbortController() : null;
        const timer = setTimeout(function () { if (controller) controller.abort(); }, config.healthTimeoutMs);

        backendCheck = fetch(API + "/monitoring/health", {
            signal: controller ? controller.signal : undefined
        })
            .then(function (r) { return r.ok; })
            .catch(function () { return false; })
            .finally(function () { clearTimeout(timer); });

        return backendCheck;
    }

    // Returns the parsed JSON response, or null if the backend is unavailable
    // or the request failed.
    async function apiRequest(method, path, body) {
        if (!(await backendAvailable())) return null;
        try {
            const r = await fetch(API + path, {
                method: method,
                headers: {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + token()
                },
                body: body === undefined ? undefined : JSON.stringify(body),
                keepalive: method !== "GET"
            });
            if (!r.ok) {
                console.warn("Exam Guard: " + method + " " + path + " failed (" + r.status + ")");
                const detail = await r.json().then(function (b) { return b && b.detail; }).catch(function () { return null; });
                lastFailure = { path: path, status: r.status, detail: typeof detail === "string" ? detail : null };
                return null;
            }
            return await r.json().catch(function () { return {}; });
        } catch (e) {
            return null;
        }
    }

    // The most recent refused request: { path, status, detail }
    let lastFailure = null;
    // Why the server refused to start the exam session (e.g. KYC), or null
    let startRefusal = null;

    // Server writes run one at a time, in order: the session is created
    // before its events arrive, and "submitted" lands before "end".
    let serverQueue = Promise.resolve();

    function enqueue(task) {
        const p = serverQueue.then(task).catch(function (e) {
            console.warn("Exam Guard: server call failed", e);
            return null;
        });
        serverQueue = p;
        return p;
    }

    // Backend session id (integer) for the attempt in progress on this page.
    let serverSessionId = null;
    let serverSessionReady = null;

    // True while the backend's OpenCV face check is receiving frames;
    // the server then logs face-absent intervals itself.
    let faceHandledByServer = false;

    // Rule-engine alerts returned by the backend
    const alertListeners = [];

    function onServerAlert(fn) {
        alertListeners.push(fn);
    }

    function emitServerAlert(alert) {
        alertListeners.forEach(function (fn) {
            try { fn(alert); } catch (e) { console.error(e); }
        });
    }

    // The server ended the session (warning limit) after a browser event
    const terminateListeners = [];

    function onServerTerminate(fn) {
        terminateListeners.push(fn);
    }

    function emitServerTerminate(data) {
        terminateListeners.forEach(function (fn) {
            try { fn(data); } catch (e) { console.error(e); }
        });
    }

    // Backend exam ids are integers. Exams created from now on carry an id;
    // older ones use their position in the list (1-based).
    function examIdOf(exam, examIndex) {
        const id = exam ? Number(exam.id) : NaN;
        return Number.isInteger(id) && id > 0 ? id : Number(examIndex) + 1;
    }

    // SQLite CURRENT_TIMESTAMP is UTC without a zone: "2026-11-26 09:30:00"
    function parseServerTime(t) {
        if (!t) return null;
        return /[zZ]|[+-]\d\d:?\d\d$/.test(t) ? t : String(t).replace(" ", "T") + "Z";
    }

    function durationSeconds(d) {
        const ms = d.duration_ms != null ? d.duration_ms
            : d.away_ms != null ? d.away_ms
            : d.idle_ms != null ? d.idle_ms : null;
        return ms == null ? null : Math.round(ms / 10) / 100;
    }


    // ------------------------------------------------------------
    // Sessions (one per exam attempt)
    // ------------------------------------------------------------

    function currentSession() {
        return readJson(sessionStorage, KEYS.session, null);
    }

    function saveLocalSession(session) {
        writeJson(sessionStorage, KEYS.session, session);

        const all = readJson(localStorage, KEYS.sessions, []);
        const i = all.findIndex(function (s) { return s.session_id === session.session_id; });
        if (i >= 0) all[i] = session; else all.push(session);
        writeJson(localStorage, KEYS.sessions, all);
    }

    // Starts a fresh attempt for the chosen exam (called from the consent page).
    function startSession(exam, examIndex) {
        const session = {
            session_id: uuid(),
            student: studentName(),
            exam_name: (exam && exam.examName) || "Examination",
            exam_index: Number(examIndex),
            exam_id: examIdOf(exam, examIndex),
            max_warnings: warningLimit(exam),
            created_at: nowIso(),
            started_at: null,
            ended_at: null,
            consent: null,
            consent_version: null,
            summary: null
        };

        saveLocalSession(session);
        return session;
    }

    function updateSession(changes) {
        const session = currentSession();
        if (!session) return null;
        Object.assign(session, changes);
        saveLocalSession(session);
        return session;
    }

    // True when the student has agreed to monitoring for the exam they picked.
    function hasConsent(examIndex) {
        const s = currentSession();
        return !!(
            s &&
            s.consent === true &&
            s.consent_version === config.consentVersion &&
            s.exam_index === Number(examIndex) &&
            !s.ended_at
        );
    }

    // Opens the backend exam session (POST /monitoring/sessions/start).
    // Resolves with the backend session id, or null when running locally.
    function markStarted() {
        const session = updateSession({ started_at: nowIso() });

        serverSessionReady = enqueue(async function () {
            if (!session) return null;
            let url = "/monitoring/sessions/start?exam_id=" + encodeURIComponent(session.exam_id);
            // The server enforces the same warning limit as the page
            if (Number.isInteger(session.max_warnings)) url += "&max_warnings=" + session.max_warnings;
            lastFailure = null;
            const r = await apiRequest("POST", url);
            serverSessionId = r && r.session_id ? r.session_id : null;
            if (!serverSessionId && lastFailure && (lastFailure.status === 401 || lastFailure.status === 403)) {
                startRefusal = lastFailure.detail || "The server refused to start the exam";
            }
            if (serverSessionId) updateSession({ server_session_id: serverSessionId });
            return serverSessionId;
        });

        logEvent("exam_started");
        return serverSessionReady;
    }

    function endSession(summary) {
        const session = updateSession({ ended_at: nowIso(), summary: summary || null });
        if (!session) return;

        const terminated = !!(summary && summary.terminated);

        enqueue(async function () {
            if (!serverSessionId) return null;
            const id = serverSessionId;
            serverSessionId = null;
            return apiRequest("POST",
                "/monitoring/sessions/" + encodeURIComponent(id) + "/end?terminated=" + terminated);
        });

        // A new attempt needs a new consent.
        sessionStorage.removeItem(KEYS.session);
    }


    // ------------------------------------------------------------
    // Consent
    // ------------------------------------------------------------

    function recordConsent(agreed, items) {
        const session = currentSession();
        if (!session) return null;

        const record = {
            session_id: session.session_id,
            student: session.student,
            exam_name: session.exam_name,
            version: config.consentVersion,
            agreed: !!agreed,
            items: items || {},
            timestamp: nowIso(),
            user_agent: navigator.userAgent
        };

        const all = readJson(localStorage, KEYS.consents, []);
        all.push(record);
        writeJson(localStorage, KEYS.consents, all);

        updateSession({
            consent: !!agreed,
            consent_version: config.consentVersion
        });
        logEvent(agreed ? "consent_given" : "consent_declined", { version: config.consentVersion });

        // Resolves once the backend has stored it (or straight away when offline);
        // the consent page waits for this before moving on.
        return enqueue(function () {
            return apiRequest("POST", "/monitoring/consent", {
                exam_id: session.exam_id,
                consent_given: !!agreed,
                consent_version: config.consentVersion
            });
        });
    }


    // ------------------------------------------------------------
    // Event log
    // ------------------------------------------------------------

    // Every event has the same shape: { session_id, type, timestamp, details }.
    function logEvent(type, details) {
        const session = currentSession();
        if (!session) return null;

        const event = {
            event_id: uuid(),
            session_id: session.session_id,
            student: session.student,
            exam_name: session.exam_name,
            type: type,
            timestamp: nowIso(),
            details: details || {}
        };

        const all = readJson(localStorage, KEYS.events, []);
        all.push(event);
        if (all.length > MAX_LOCAL_EVENTS) all.splice(0, all.length - MAX_LOCAL_EVENTS);
        writeJson(localStorage, KEYS.events, all);

        sendEventToServer(event);

        window.dispatchEvent(new CustomEvent("examguard:event", { detail: event }));
        return event;
    }

    // Names the backend rule engine expects
    const SERVER_EVENT_TYPE = { tab_hidden: "tab_switch" };

    // Recorded by their own endpoints, not as events
    const NOT_SENT_AS_EVENTS = ["consent_given", "consent_declined"];

    // Detected on the server from the live stream
    const SERVER_CAMERA_EVENTS = ["face_absent", "multiple_faces", "looking_away", "head_tilt"];

    // POST /monitoring/events. Any rule-engine alerts in the reply go to listeners.
    function sendEventToServer(event) {
        if (NOT_SENT_AS_EVENTS.includes(event.type)) return;

        enqueue(async function () {
            if (!serverSessionId) return null;

            // While the live stream runs, the backend's OpenCV check logs face,
            // multiple-face and eye-gaze intervals itself; sending the browser's
            // own versions too would count the same moment twice.
            if (faceHandledByServer && SERVER_CAMERA_EVENTS.includes(event.type)) return null;

            const r = await apiRequest("POST", "/monitoring/events", {
                session_id: serverSessionId,
                event_type: SERVER_EVENT_TYPE[event.type] || event.type,
                description: describe(event.type).label,
                duration_seconds: durationSeconds(event.details),
                metadata: Object.assign({
                    client_event_id: event.event_id,
                    client_timestamp: event.timestamp
                }, event.details)
            });

            if (r && Array.isArray(r.alerts_generated)) {
                r.alerts_generated.forEach(emitServerAlert);
            }

            // The server's warning limit was reached by this event
            if (r && r.session_terminated) {
                emitServerTerminate({ reason: "warning_limit", message: "Monitoring warning limit reached." });
            }
            return r;
        });
    }

    function describe(type) {
        return EVENT_TYPES[type] || { label: type, severity: "low" };
    }

    // Server alerts carry their own severity
    function severityOf(event) {
        return event.severity || describe(event.type).severity;
    }

    // Indicative risk for the examiner view. The official rules run on the server.
    function riskOf(events) {
        let score = 0;
        events.forEach(function (e) {
            score += SEVERITY_WEIGHT[severityOf(e)] || 0;
        });
        let level = "clean";
        if (score >= 9) level = "high";          // e.g. three serious alerts
        else if (score >= 4) level = "medium";   // e.g. a tab switch plus a copy attempt
        else if (score > 0) level = "low";
        return { score: score, level: level };
    }

    // ---- Reading, for the examiner/admin Monitoring page ----

    // The backend only stores exam ids; names come from the exam list.
    function examNames() {
        const names = {};
        readJson(localStorage, "examinations", []).forEach(function (exam, i) {
            names[examIdOf(exam, i)] = exam.examName || "Examination";
        });
        return names;
    }

    async function loadSessions() {
        const remote = await apiRequest("GET", "/monitoring/sessions");

        if (Array.isArray(remote)) {
            const names = examNames();
            return {
                source: "server",
                sessions: remote.map(function (s) {
                    return {
                        session_id: s.session_id,
                        student: s.student || ("Student #" + s.student_id),
                        exam_id: s.exam_id,
                        exam_name: names[s.exam_id] || ("Exam #" + s.exam_id),
                        created_at: parseServerTime(s.started_at),
                        started_at: parseServerTime(s.started_at),
                        ended_at: parseServerTime(s.ended_at),
                        status: s.status,
                        warning_count: s.warning_count,
                        max_warnings: s.max_warnings,
                        event_count: s.event_count,
                        alert_count: s.alert_count,
                        consent: s.consent_given === 1 ? true : s.consent_given === 0 ? false : null,
                        summary: s.status === "terminated" ? { terminated: true } : null
                    };
                })
            };
        }

        return { source: "local", sessions: readJson(localStorage, KEYS.sessions, []) };
    }

    async function loadEvents(sessionId) {
        const remote = await apiRequest("GET",
            "/monitoring/sessions/" + encodeURIComponent(sessionId) + "/events");

        if (remote && Array.isArray(remote.events)) {
            const events = remote.events.map(function (e) {
                const details = Object.assign({}, e.metadata || {});
                // Face-absent intervals from the OpenCV check
                if (details.start_time) details.started_at = details.start_time;
                if (details.end_time) details.ended_at = details.end_time;
                if (e.duration_seconds != null && details.duration_ms == null &&
                    details.away_ms == null && details.idle_ms == null) {
                    details.duration_ms = Math.round(e.duration_seconds * 1000);
                }
                return {
                    event_id: "srv-e" + e.id,
                    session_id: sessionId,
                    type: e.event_type,
                    timestamp: details.client_timestamp || parseServerTime(e.occurred_at),
                    details: details
                };
            });

            const alerts = (remote.alerts || []).map(function (a) {
                return {
                    event_id: "srv-a" + a.id,
                    session_id: sessionId,
                    type: "alert",
                    severity: a.severity,
                    timestamp: parseServerTime(a.created_at),
                    details: { message: a.message, rule: a.alert_type, status: a.status }
                };
            });

            return events.concat(alerts);
        }

        return readJson(localStorage, KEYS.events, []).filter(function (e) {
            return e.session_id === sessionId;
        });
    }

    async function calculateIntegrityScore(sessionId) {
        return apiRequest("POST",
            "/integrity/sessions/" + encodeURIComponent(sessionId) + "/calculate");
    }

    async function generateIntegrityReport(sessionId) {
        return apiRequest("POST",
            "/reports/generate-from-session/" + encodeURIComponent(sessionId));
    }

    // Rule-engine alerts across all sessions (GET /monitoring/alerts).
    // Returns null when the backend isn't available: alerts only exist there.
    async function loadAlerts() {
        const r = await apiRequest("GET", "/monitoring/alerts");
        if (!r || !Array.isArray(r.alerts)) return null;
        return r.alerts.map(function (a) {
            return {
                id: a.alert_id,
                session_id: a.session_id,
                event_id: a.event_id,
                rule: a.alert_type,
                severity: a.severity,
                message: a.message,
                created_at: parseServerTime(a.created_at),
                status: a.status,
                student_id: a.student_id,
                exam_id: a.exam_id
            };
        });
    }

    // Counts for the dashboards (GET /monitoring/dashboard/summary), or null offline.
    async function loadSummary() {
        return await apiRequest("GET", "/monitoring/dashboard/summary");
    }

    // status: "new" | "reviewed" | "dismissed". Resolves true on success.
    async function setAlertStatus(alertId, status) {
        const r = await apiRequest("PATCH",
            "/monitoring/alerts/" + encodeURIComponent(alertId) + "/status", { status: status });
        return !!r;
    }

    async function captureEvidence(video, eventType) {
        if (!["face_absent", "looking_away"].includes(eventType)) {
            throw new Error("Unsupported evidence event.");
        }
        if (!video || video.readyState < 2 || !video.videoWidth) {
            throw new Error("The webcam frame is not ready.");
        }

        const canvas = document.createElement("canvas");
        const width = Math.min(video.videoWidth, 640);
        const height = Math.round(width * video.videoHeight / video.videoWidth);
        canvas.width = width;
        canvas.height = height;
        canvas.getContext("2d").drawImage(video, 0, 0, width, height);

        const image = await new Promise(function (resolve, reject) {
            canvas.toBlob(function (blob) {
                if (blob) resolve(blob);
                else reject(new Error("Could not encode the webcam frame."));
            }, "image/jpeg", 0.82);
        });

        let sessionId = serverSessionId;
        if (!sessionId && serverSessionReady) {
            sessionId = await serverSessionReady;
        }
        if (!sessionId) {
            const session = currentSession();
            sessionId = session && session.server_session_id;
        }
        if (!sessionId) {
            throw new Error("The active server exam session is unavailable.");
        }

        const formData = new FormData();
        formData.append("session_id", String(sessionId));
        formData.append("event_type", eventType);
        formData.append("file", image, eventType + ".jpg");
        const response = await fetch(API + "/evidence/auto-capture", {
            method: "POST",
            headers: { Authorization: "Bearer " + token() },
            body: formData
        });
        const data = await response.json().catch(function () { return {}; });
        if (!response.ok) {
            throw new Error(data.detail || "Could not save event screenshot evidence.");
        }
        return data;
    }

    function loadAllLocalEvents() {
        return readJson(localStorage, KEYS.events, []);
    }


    // ------------------------------------------------------------
    // State intervals (face absent, looking away, ...)
    // ------------------------------------------------------------

    // Feed it the current state once per detection; when a non-"ok" state ends
    // it logs one event with started_at / ended_at / duration_ms.
    function createIntervalTracker() {
        let state = "ok";
        let since = null;

        function close() {
            if (state !== "ok" && since) {
                const end = new Date();
                logEvent(state, {
                    started_at: since.toISOString(),
                    ended_at: end.toISOString(),
                    duration_ms: end - since
                });
            }
        }

        return {
            update: function (next) {
                if (next === state) return;
                close();
                state = next;
                since = next === "ok" ? null : new Date();
            },
            flush: function () {
                close();
                state = "ok";
                since = null;
            },
            current: function () { return state; }
        };
    }


    // ------------------------------------------------------------
    // Live frame stream to the backend (F1)
    // ------------------------------------------------------------

    // Streams webcam frames to the backend's OpenCV face check
    // (WebSocket /ws/face-monitor, see backend/face_ws.py):
    //   1. send {"token": JWT}   2. send {"session_id": id}
    //   3. wait for {"authenticated": true}
    //   4. send binary JPEG frames; each gets a JSON reply with face_status
    //      and any rule-engine alerts in database_result.alerts_generated.
    // One frame is in flight at a time. Reconnects with backoff.
    function startStream(video, options) {
        const opts = options || {};
        const onStatus = opts.onStatus || function () {};
        const onAlert = opts.onAlert || function () {};
        const onTerminate = opts.onTerminate || function () {};
        const onFace = opts.onFace || function () {};

        const session = currentSession();
        let ws = null;
        let timer = null;
        let retry = 0;
        let stopped = false;
        let authed = false;
        let refused = false;
        let waitingSince = 0;
        const canvas = document.createElement("canvas");
        const ctx = canvas.getContext("2d");

        if (!session || session.consent !== true) {
            onStatus("blocked", "Live stream blocked: no consent recorded.");
            return { stop: function () {} };
        }

        function sendFrame() {
            if (!authed || !ws || ws.readyState !== WebSocket.OPEN) return;
            if (video.readyState < 2 || !video.videoWidth) return;
            // Wait for the reply to the previous frame (give up after 5 s)
            if (waitingSince && Date.now() - waitingSince < 5000) return;

            const w = config.frameWidth;
            const h = Math.round(w * video.videoHeight / video.videoWidth);
            canvas.width = w;
            canvas.height = h;
            ctx.drawImage(video, 0, 0, w, h);

            waitingSince = Date.now();
            canvas.toBlob(function (blob) {
                if (blob && ws && ws.readyState === WebSocket.OPEN) {
                    ws.send(blob);
                } else {
                    waitingSince = 0;
                }
            }, "image/jpeg", config.jpegQuality);
        }

        function connect(sessionId) {
            if (stopped) return;
            onStatus("connecting", "Connecting live stream…");

            try {
                ws = new WebSocket(WS_BASE + "/ws/face-monitor");
            } catch (e) {
                scheduleReconnect(sessionId);
                return;
            }

            ws.onopen = function () {
                ws.send(JSON.stringify({ token: token() }));
                ws.send(JSON.stringify({ session_id: sessionId }));
            };

            ws.onmessage = function (msg) {
                let data;
                try { data = JSON.parse(msg.data); } catch (e) { return; }
                if (!data) return;

                if (data.authenticated === false) {
                    refused = true;
                    onStatus("blocked", "Live stream refused: " + (data.message || "not authorised"));
                    return;
                }

                if (data.authenticated === true) {
                    authed = true;
                    retry = 0;
                    faceHandledByServer = true;
                    onStatus("live", "Live stream connected");
                    logEvent("stream_connected");
                    clearInterval(timer);
                    timer = setInterval(sendFrame, Math.round(1000 / config.frameRate));
                    return;
                }

                if (data.error) {
                    waitingSince = 0;
                    console.warn("Exam Guard face monitor:", data.error);
                    return;
                }

                if (data.face_status) {
                    waitingSince = 0;
                    onFace(data.face_status, data.face_count, data.gaze_status, data.gaze_direction,
                        data.tilt_status, data.tilt_direction);
                }

                const alerts = data.database_result && data.database_result.alerts_generated;
                if (Array.isArray(alerts)) alerts.forEach(onAlert);

                if (data.type === "alert") onAlert(data);
                if (data.type === "terminate") onTerminate(data);
            };

            ws.onclose = function () {
                clearInterval(timer);
                const wasLive = authed;
                authed = false;
                waitingSince = 0;
                faceHandledByServer = false;
                if (stopped) return;
                if (wasLive) logEvent("stream_lost");
                if (refused) return;
                scheduleReconnect(sessionId);
            };

            ws.onerror = function () { /* onclose follows */ };
        }

        function scheduleReconnect(sessionId) {
            if (stopped) return;
            retry++;
            const wait = Math.min(30000, 1000 * Math.pow(2, retry));
            onStatus("reconnecting", "Live stream lost, retrying in " + Math.round(wait / 1000) + "s");
            setTimeout(function () { connect(sessionId); }, wait);
        }

        backendAvailable().then(function (ok) {
            if (stopped) return;
            if (!ok) {
                onStatus("offline", "Server monitoring offline (checks run in this browser)");
                return;
            }
            Promise.resolve(serverSessionReady || serverSessionId).then(function (id) {
                if (stopped) return;
                if (id) {
                    connect(id);
                } else {
                    onStatus("offline", "No server session (checks run in this browser)");
                }
            });
        });

        return {
            stop: function () {
                stopped = true;
                clearInterval(timer);
                faceHandledByServer = false;
                if (ws) {
                    try { ws.close(1000, "exam finished"); } catch (e) {}
                }
            }
        };
    }


    // ------------------------------------------------------------
    // Browser activity tracking (F2)
    // ------------------------------------------------------------

    // Logs tab switches, focus loss, fullscreen exit, clipboard use, right-clicks,
    // blocked shortcuts and inactivity. onViolation(type, event) lets the exam
    // page count warnings and show a message.
    function startBrowserActivity(options) {
        const opts = options || {};
        const onViolation = opts.onViolation || function () {};

        let hiddenAt = null;
        let blurredAt = null;
        let blurTimer = null;
        let suppressUntil = 0;
        let lastInput = Date.now();
        let idleLogged = false;
        let inFullscreen = !!document.fullscreenElement;
        const counts = { keys: 0, clicks: 0 };
        const listeners = [];

        function on(target, name, fn, capture) {
            target.addEventListener(name, fn, capture);
            listeners.push([target, name, fn, capture]);
        }

        function violation(type, details) {
            const ev = logEvent(type, details);
            onViolation(type, ev);
        }

        function suppressed() {
            return Date.now() < suppressUntil;
        }

        // Native alert/confirm dialogs can steal focus or leave full screen;
        // don't count those as violations.
        const nativeAlert = window.alert;
        const nativeConfirm = window.confirm;
        window.alert = function () {
            suppressUntil = Date.now() + 60000;
            try { return nativeAlert.apply(window, arguments); }
            finally { suppressUntil = Date.now() + 600; }
        };
        window.confirm = function () {
            suppressUntil = Date.now() + 60000;
            try { return nativeConfirm.apply(window, arguments); }
            finally { suppressUntil = Date.now() + 600; }
        };

        // Tab switch / minimise
        on(document, "visibilitychange", function () {
            if (document.hidden) {
                hiddenAt = new Date();
                violation("tab_hidden", { started_at: hiddenAt.toISOString() });
            } else if (hiddenAt) {
                logEvent("tab_visible", { away_ms: new Date() - hiddenAt });
                hiddenAt = null;
            }
        });

        // Focus loss without a tab switch (another app, second monitor, devtools)
        on(window, "blur", function () {
            if (suppressed()) return;
            clearTimeout(blurTimer);
            blurTimer = setTimeout(function () {
                if (document.hidden || suppressed() || document.hasFocus()) return;
                blurredAt = new Date();
                violation("window_blur", { started_at: blurredAt.toISOString() });
            }, 250);
        });

        on(window, "focus", function () {
            clearTimeout(blurTimer);
            if (blurredAt) {
                logEvent("window_focus", { away_ms: new Date() - blurredAt });
                blurredAt = null;
            }
        });

        // Full screen
        on(document, "fullscreenchange", function () {
            const now = !!document.fullscreenElement;
            if (inFullscreen && !now && !suppressed()) {
                violation("fullscreen_exit");
            }
            inFullscreen = now;
        });

        // Clipboard
        ["copy", "cut", "paste"].forEach(function (name) {
            on(document, name, function (e) {
                e.preventDefault();
                violation(name);
            });
        });

        on(document, "contextmenu", function (e) {
            e.preventDefault();
            violation("right_click");
        });

        // Shortcuts: print, save, view source, select all, devtools
        on(document, "keydown", function (e) {
            const key = (e.key || "").toLowerCase();
            const mod = e.ctrlKey || e.metaKey;
            const blocked =
                (mod && ["p", "s", "u", "a"].includes(key)) ||
                (mod && e.shiftKey && ["i", "j", "c"].includes(key)) ||
                key === "f12";
            if (blocked) {
                e.preventDefault();
                violation("blocked_shortcut", { key: (mod ? "Ctrl+" : "") + (e.shiftKey ? "Shift+" : "") + e.key });
            }
        }, true);

        on(document, "keyup", function (e) {
            if (e.key === "PrintScreen") {
                violation("blocked_shortcut", { key: "PrintScreen" });
            }
        });

        // Interaction tracking + inactivity
        function touched() {
            lastInput = Date.now();
            idleLogged = false;
        }
        on(document, "keydown", function () { counts.keys++; touched(); });
        on(document, "mousedown", function () { counts.clicks++; touched(); });
        on(document, "mousemove", touched);
        on(document, "touchstart", touched);

        const idleTimer = setInterval(function () {
            const idle = Date.now() - lastInput;
            if (!idleLogged && idle >= config.idleAfterMs && !document.hidden) {
                idleLogged = true;
                logEvent("inactive", { idle_ms: idle });
            }
        }, 5000);

        return {
            stop: function () {
                clearInterval(idleTimer);
                clearTimeout(blurTimer);
                listeners.forEach(function (l) { l[0].removeEventListener(l[1], l[2], l[3]); });
                window.alert = nativeAlert;
                window.confirm = nativeConfirm;
            },
            stats: function () {
                return { keys: counts.keys, clicks: counts.clicks };
            }
        };
    }

    // Warning limit for an exam: its own maxWarnings if set, otherwise the default. 0 = never auto-submit.
    function warningLimit(exam) {
        const raw = exam ? exam.maxWarnings : null;
        const n = (raw === null || raw === undefined || raw === "") ? NaN : Number(raw);
        return Number.isFinite(n) && n >= 0 ? Math.floor(n) : config.defaultMaxWarnings;
    }

    function enterFullscreen() {
        const el = document.documentElement;
        if (document.fullscreenElement || !el.requestFullscreen) return Promise.resolve(false);
        return el.requestFullscreen().then(function () { return true; }).catch(function () { return false; });
    }


    // ------------------------------------------------------------
    // Toast warnings (shown to the student during the exam)
    // ------------------------------------------------------------

    function toast(message, severity, action) {
        let stack = document.getElementById("egToasts");
        if (!stack) {
            stack = document.createElement("div");
            stack.id = "egToasts";
            stack.className = "eg-toasts";
            stack.setAttribute("role", "status");
            stack.setAttribute("aria-live", "polite");
            document.body.appendChild(stack);
        }

        const item = document.createElement("div");
        item.className = "eg-toast " + (severity || "medium");

        const text = document.createElement("span");
        text.textContent = message;
        item.appendChild(text);

        if (action) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = action.label;
            btn.addEventListener("click", function () {
                action.run();
                item.remove();
            });
            item.appendChild(btn);
        }

        stack.appendChild(item);
        while (stack.children.length > 3) stack.firstChild.remove();
        setTimeout(function () { item.remove(); }, action ? 9000 : 5000);
    }


    window.ExamMonitor = {
        config: config,
        EVENT_TYPES: EVENT_TYPES,
        backendAvailable: backendAvailable,
        currentSession: currentSession,
        startSession: startSession,
        hasConsent: hasConsent,
        recordConsent: recordConsent,
        markStarted: markStarted,
        startRefusal: function () { return startRefusal; },
        endSession: endSession,
        logEvent: logEvent,
        describe: describe,
        severityOf: severityOf,
        riskOf: riskOf,
        onServerAlert: onServerAlert,
        onServerTerminate: onServerTerminate,
        examIdOf: examIdOf,
        isFaceServerMonitoring: function () { return faceHandledByServer; },
        loadSessions: loadSessions,
        loadEvents: loadEvents,
        calculateIntegrityScore: calculateIntegrityScore,
        generateIntegrityReport: generateIntegrityReport,
        loadAlerts: loadAlerts,
        loadSummary: loadSummary,
        setAlertStatus: setAlertStatus,
        captureEvidence: captureEvidence,
        loadAllLocalEvents: loadAllLocalEvents,
        createIntervalTracker: createIntervalTracker,
        startStream: startStream,
        startBrowserActivity: startBrowserActivity,
        enterFullscreen: enterFullscreen,
        warningLimit: warningLimit,
        toast: toast
    };

})();
