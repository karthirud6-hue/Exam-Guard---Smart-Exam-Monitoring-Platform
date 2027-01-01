(function () {
    "use strict";

    const monitor = window.ExamMonitor;
    const mode = document.querySelector("[data-report-mode]").dataset.reportMode;
    const groups = { low: [], medium: [], high: [] };
    let activeRisk = "low";
    let selectedSessionId = null;
    let sessionRows = [];
    let reportRequestId = 0;

    function setText(id, value) {
        const node = document.getElementById(id);
        if (node) node.textContent = value;
    }

    function appendInlineMarkdown(parent, text) {
        const pattern = /\*\*(.+?)\*\*|`([^`]+)`/g;
        let lastIndex = 0;
        let match;
        while ((match = pattern.exec(text)) !== null) {
            parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
            const node = document.createElement(match[1] ? "strong" : "code");
            node.textContent = match[1] || match[2];
            parent.appendChild(node);
            lastIndex = pattern.lastIndex;
        }
        parent.appendChild(document.createTextNode(text.slice(lastIndex)));
    }

    function renderReportMarkdown(container, markdown) {
        const source = String(markdown)
            .replace(/\r\n?/g, "\n")
            .replace(/[ \t]+(?=#{1,6}\s)/g, "\n")
            .replace(/\s+---+\s*/g, "\n")
            .replace(/\s+(?=\d+\.\s+\*\*)/g, "\n")
            .replace(/\s+(?=[*-]\s+\*\*)/g, "\n");
        const lines = source.split("\n");
        let paragraph = [];
        let list = null;
        let listType = "";
        container.replaceChildren();

        function flushParagraph() {
            if (!paragraph.length) return;
            const node = document.createElement("p");
            appendInlineMarkdown(node, paragraph.join(" "));
            container.appendChild(node);
            paragraph = [];
        }

        function flushList() {
            if (!list) return;
            container.appendChild(list);
            list = null;
            listType = "";
        }

        lines.forEach(function (line) {
            const trimmed = line.trim();
            if (!trimmed) {
                flushParagraph();
                flushList();
                return;
            }

            const heading = trimmed.match(/^(#{1,6})\s+(.+)$/);
            if (heading) {
                flushParagraph();
                flushList();
                const level = Math.min(4, heading[1].length + 1);
                const node = document.createElement("h" + level);
                appendInlineMarkdown(node, heading[2]);
                container.appendChild(node);
                return;
            }

            if (/^---+$/.test(trimmed)) {
                flushParagraph();
                flushList();
                container.appendChild(document.createElement("hr"));
                return;
            }

            const item = trimmed.match(/^(?:[-*]\s+|\d+\.\s+)(.+)$/);
            if (item) {
                flushParagraph();
                const nextType = /^\d+\./.test(trimmed) ? "ol" : "ul";
                if (listType !== nextType) {
                    flushList();
                    list = document.createElement(nextType);
                    listType = nextType;
                }
                const node = document.createElement("li");
                appendInlineMarkdown(node, item[1]);
                list.appendChild(node);
                return;
            }

            flushList();
            paragraph.push(trimmed);
        });

        flushParagraph();
        flushList();
    }

    function dateText(value) {
        if (!value) return "—";
        const date = new Date(value);
        return Number.isNaN(date.getTime())
            ? "—"
            : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    }

    function displayLevel(level) {
        return level === "clean" ? "Low · no alert signals" : level[0].toUpperCase() + level.slice(1);
    }

    function getEventSummary(events) {
        const counts = new Map();
        events.forEach(function (event) {
            const info = monitor.describe(event.type);
            const label = info.label || event.type || "Event";
            counts.set(label, (counts.get(label) || 0) + 1);
        });
        return Array.from(counts.entries()).sort(function (a, b) {
            return b[1] - a[1] || a[0].localeCompare(b[0]);
        });
    }

    function appendEventSummary(list, empty, events) {
        list.replaceChildren();
        const rows = getEventSummary(events);
        empty.hidden = rows.length > 0;
        rows.forEach(function (item) {
            const li = document.createElement("li");
            const badge = document.createElement("span");
            badge.className = "badge neutral";
            badge.textContent = String(item[1]);
            const label = document.createElement("strong");
            label.textContent = item[0];
            const meta = document.createElement("small");
            meta.textContent = item[1] === 1 ? "1 event" : item[1] + " events";
            const detail = document.createElement("div");
            detail.append(label, meta);
            li.append(badge, detail);
            list.appendChild(li);
        });
    }

    function renderReportSession(row) {
        if (!row) {
            ["reportStudent", "reportExam", "reportStarted", "reportEventCount", "reportAlertCount", "reportScore", "reportRisk"]
                .forEach(function (id) { setText(id, "—"); });
            clearSessionReport();
            appendEventSummary(document.getElementById("reportEvents"), document.getElementById("reportEventsEmpty"), []);
            return;
        }

        setText("reportStudent", row.session.student || "Student");
        setText("reportExam", row.session.exam_name || "Examination");
        setText("reportStarted", dateText(row.session.started_at || row.session.created_at));
        setText("reportEventCount", String(row.events.length));
        setText("reportAlertCount", String(row.alerts.length));
        setText("reportRisk", displayLevel(row.risk.level));
        appendEventSummary(document.getElementById("reportEvents"), document.getElementById("reportEventsEmpty"), row.events);
        loadSessionReport(row.session.session_id);
    }

    function reportTargets() {
        return mode === "reports"
            ? { score: "reportScore", risk: "reportRisk", status: "aiReportStatus", text: "aiReportText" }
            : { score: "reviewScore", risk: "reviewRisk", status: "reviewAiStatus", text: "reviewAiText" };
    }

    function clearSessionReport() {
        reportRequestId += 1;
        const targets = reportTargets();
        setText(targets.score, "Not provided");
        setText(targets.risk, "Not provided");
        setText(targets.status, "Unavailable");
        setText(targets.text, "No session is selected.");
    }

    async function loadSessionReport(sessionId) {
        const requestId = ++reportRequestId;
        const targets = reportTargets();
        setText(targets.score, "Calculating…");
        setText(targets.risk, "Calculating…");
        setText(targets.status, "Waiting");
        setText(targets.text, "Calculating the session score…");

        const score = await monitor.calculateIntegrityScore(sessionId);
        if (requestId !== reportRequestId) return;
        if (!score || typeof score.integrity_score !== "number") {
            setText(targets.score, "Unavailable");
            setText(targets.risk, "Unavailable");
            setText(targets.status, "Unavailable");
            setText(targets.text, "Could not calculate the score. Check the backend connection and examiner/admin access.");
            return;
        }

        setText(targets.score, score.integrity_score + " / 100");
        setText(targets.risk, displayLevel(score.risk_level));
        setText(targets.status, "Generating");
        setText(targets.text, "Generating a report from recorded session data…");

        const result = await monitor.generateIntegrityReport(sessionId);
        if (requestId !== reportRequestId) return;
        if (!result || typeof result.report !== "string" || !result.report.trim()) {
            setText(targets.status, "Unavailable");
            setText(targets.text, "Could not generate the report. Check the backend connection and GEMINI_API_KEY configuration.");
            return;
        }
        setText(targets.status, "Generated");
        renderReportMarkdown(document.getElementById(targets.text), result.report);
    }

    function selectSession(row) {
        selectedSessionId = row.session.session_id;
        renderReviewList();
        setText("reviewSessionTitle", (row.session.student || "Student") + " · " + (row.session.exam_name || "Examination"));
        setText("reviewSessionMeta", dateText(row.session.started_at || row.session.created_at) +
            " · Indicative event risk: " + displayLevel(row.risk.level));
        appendEventSummary(document.getElementById("reviewEvents"), document.getElementById("reviewEventsEmpty"), row.events);
        loadSessionReport(row.session.session_id);
    }

    function renderReviewList() {
        const list = document.getElementById("reviewSessions");
        const empty = document.getElementById("reviewEmpty");
        const rows = groups[activeRisk];
        list.replaceChildren();
        empty.hidden = rows.length > 0;
        setText("reviewGroupTitle", activeRisk[0].toUpperCase() + activeRisk.slice(1) + "-risk sessions");
        setText("reviewGroupCount", rows.length + (rows.length === 1 ? " session" : " sessions"));

        rows.forEach(function (row) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "review-session";
            button.setAttribute("aria-pressed", String(row.session.session_id === selectedSessionId));
            const label = document.createElement("span");
            label.textContent = (row.session.student || "Student") + " · " + (row.session.exam_name || "Examination");
            const meta = document.createElement("small");
            meta.textContent = dateText(row.session.started_at || row.session.created_at) +
                " · " + row.alerts.length + (row.alerts.length === 1 ? " alert" : " alerts");
            button.append(label, meta);
            button.addEventListener("click", function () { selectSession(row); });
            list.appendChild(button);
        });
    }

    function changeRisk(risk) {
        activeRisk = risk;
        document.querySelectorAll("[data-risk-tab]").forEach(function (tab) {
            tab.setAttribute("aria-selected", String(tab.dataset.riskTab === risk));
        });
        const row = groups[risk].find(function (item) {
            return item.session.session_id === selectedSessionId;
        }) || groups[risk][0];
        renderReviewList();
        if (row) {
            selectSession(row);
        } else {
            selectedSessionId = null;
            setText("reviewSessionTitle", "No session selected");
            setText("reviewSessionMeta", "Sessions will appear when monitoring data is available.");
            clearSessionReport();
            appendEventSummary(document.getElementById("reviewEvents"), document.getElementById("reviewEventsEmpty"), []);
        }
    }

    async function load() {
        const source = await monitor.loadSessions();
        setText("reportSource", source.source === "server" ? "Session data: server" : "Session data: this browser");

        const sessionSelect = document.getElementById("reportSession");
        if (sessionSelect) {
            sessionSelect.replaceChildren(new Option("Select a session", ""));
            source.sessions.forEach(function (session) {
                const option = new Option(
                    (session.student || "Student") + " · " + (session.exam_name || "Examination") +
                        " · " + dateText(session.started_at || session.created_at),
                    String(session.session_id)
                );
                sessionSelect.appendChild(option);
            });
        }

        sessionRows = await Promise.all(source.sessions.map(async function (session) {
            const records = await monitor.loadEvents(session.session_id);
            const events = records.filter(function (event) { return event.type !== "alert"; });
            const alerts = records.filter(function (event) { return event.type === "alert"; });
            const risk = monitor.riskOf(alerts);
            const group = risk.level === "clean" ? "low" : risk.level;
            const row = { session: session, events: events, alerts: alerts, risk: risk, group: group };
            groups[group].push(row);
            return row;
        }));

        if (mode === "reports") {
            const requested = new URLSearchParams(location.search).get("session_id");
            const row = sessionRows.find(function (item) {
                return String(item.session.session_id) === requested;
            }) || sessionRows[0];
            if (row) {
                sessionSelect.value = String(row.session.session_id);
                renderReportSession(row);
            } else {
                renderReportSession(null);
                document.getElementById("reportEventsEmpty").textContent = "No monitored sessions are available.";
            }
        } else {
            changeRisk(activeRisk);
        }
    }

    if (mode === "reports") {
        document.getElementById("reportSession").addEventListener("change", function (event) {
            const row = sessionRows.find(function (item) {
                return String(item.session.session_id) === event.target.value;
            });
            renderReportSession(row || null);
        });
    } else {
        document.querySelectorAll("[data-risk-tab]").forEach(function (tab) {
            tab.addEventListener("click", function () { changeRisk(tab.dataset.riskTab); });
        });
    }

    load().catch(function (error) {
        console.error("Could not load integrity-report session data.", error);
        setText("reportSource", "Could not load session data");
        if (mode === "reports") {
            const select = document.getElementById("reportSession");
            select.replaceChildren(new Option("Session data could not be loaded", ""));
            document.getElementById("reportEventsEmpty").hidden = false;
            document.getElementById("reportEventsEmpty").textContent = "Session data could not be loaded. Check the backend connection and try again.";
        } else {
            document.getElementById("reviewEmpty").hidden = false;
            document.getElementById("reviewEmpty").textContent = "Session data could not be loaded. Check the backend connection and try again.";
        }
    });
})();
