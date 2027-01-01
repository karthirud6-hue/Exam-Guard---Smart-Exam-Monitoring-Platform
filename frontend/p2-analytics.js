(function () {
    "use strict";

    const status = document.getElementById("analyticsStatus");
    const filter = document.getElementById("analyticsExamFilter");
    const studentFilter = document.getElementById("analyticsStudentFilter");
    const token = typeof getToken === "function" ? getToken() : null;
    const api = typeof API_BASE !== "undefined"
        ? API_BASE
        : location.protocol + "//" + location.hostname + ":8000";
    const riskColors = {
        Low: "var(--success)",
        Medium: "var(--warning)",
        High: "var(--danger)"
    };
    const clusterColors = ["#b4566e", "#15803d", "#7c3aed"];

    function setStatus(message, isError) {
        if (!status) return;
        status.textContent = message;
        status.style.color = isError ? "var(--danger)" : "var(--muted)";
    }

    function empty(target, message) {
        const node = document.getElementById(target);
        if (!node) return;
        const text = document.createElement("p");
        text.className = "empty";
        text.textContent = message;
        node.replaceChildren(text);
    }

    function number(value, fallback) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : fallback;
    }

    function renderSummary(data) {
        const node = document.getElementById("analyticsSummary");
        if (!node) return;
        const kpis = data.kpis || {};
        const average = kpis.average_integrity_score;
        const metrics = [
            ["Exam sessions", data.total_sessions],
            ["Scored sessions", data.scored_sessions],
            ["Scoring coverage", number(kpis.scoring_coverage_percentage, 0).toFixed(1) + "%"],
            ["Average integrity score", average == null ? "—" : number(average, 0).toFixed(1) + "/100"],
            ["High-risk sessions", number(kpis.high_risk_percentage, 0).toFixed(1) + "%"],
            ["Average warnings", number(kpis.average_warning_count, 0).toFixed(1)]
        ];
        node.replaceChildren(...metrics.map(function (metric) {
            const card = document.createElement("div");
            card.className = "card analytics-stat";
            const label = document.createElement("span");
            label.textContent = metric[0];
            const value = document.createElement("strong");
            value.textContent = String(metric[1]);
            card.append(label, value);
            return card;
        }));
    }

    function renderDistribution(data) {
        const node = document.getElementById("integrityDistribution");
        if (!node) return;
        const bins = Array.isArray(data.bins) ? data.bins : [];
        if (!data.total_scored_sessions) {
            empty("integrityDistribution", "No integrity scores have been calculated yet.");
            return;
        }

        const max = Math.max(1, ...bins.map(function (item) {
            return number(item.count, 0);
        }));
        const chart = document.createElement("div");
        chart.className = "score-chart";
        bins.forEach(function (item) {
            const count = Math.max(0, number(item.count, 0));
            const group = document.createElement("div");
            group.className = "score-bin";
            const countLabel = document.createElement("strong");
            countLabel.className = "score-bin-count";
            countLabel.textContent = String(count);
            const track = document.createElement("div");
            track.className = "score-bin-track";
            track.setAttribute("role", "img");
            track.setAttribute("aria-label", item.range + ": " + count + " sessions");
            const fill = document.createElement("div");
            fill.className = "score-bin-fill";
            fill.style.height = Math.max(2, count / max * 100) + "%";
            track.appendChild(fill);
            const label = document.createElement("span");
            label.className = "score-bin-label";
            label.textContent = item.range;
            group.append(countLabel, track, label);
            chart.appendChild(group);
        });
        node.replaceChildren(chart);
    }

    function renderRiskDistribution(data) {
        const node = document.getElementById("riskDistribution");
        if (!node) return;
        const items = Array.isArray(data.distribution) ? data.distribution : [];
        if (!data.total_scored_sessions) {
            empty("riskDistribution", "Risk classifications will appear after sessions are scored.");
            return;
        }

        const chart = document.createElement("div");
        chart.className = "cohort-row";
        const bar = document.createElement("div");
        bar.className = "cohort-bar";
        bar.setAttribute("role", "img");
        bar.setAttribute("aria-label", "Overall risk classification distribution");
        items.forEach(function (item) {
            const count = Math.max(0, number(item.count, 0));
            const segment = document.createElement("span");
            segment.className = "cohort-bar-segment";
            segment.style.width = Math.max(0, number(item.percentage, 0)) + "%";
            segment.style.backgroundColor = riskColors[item.risk_level] || "var(--muted)";
            segment.title = item.risk_level + ": " + count + " (" + item.percentage + "%)";
            bar.appendChild(segment);
        });

        const legend = document.createElement("p");
        legend.className = "analytics-legend";
        legend.textContent = items.map(function (item) {
            return item.risk_level + ": " + item.count + " (" + item.percentage + "%)";
        }).join(" · ");
        chart.append(bar, legend);
        node.replaceChildren(chart);
    }

    function renderHeatmap(data) {
        const node = document.getElementById("eventHeatmap");
        if (!node) return;
        if (!Array.isArray(data.event_types) || !data.event_types.length) {
            empty("eventHeatmap", "No timestamped monitoring events are available.");
            return;
        }

        const buckets = Array.isArray(data.time_buckets) ? data.time_buckets : [];
        const cells = Array.isArray(data.cells) ? data.cells : [];
        const lookup = new Map(cells.map(function (cell) {
            return [cell.event_type + "|" + cell.time_bucket, number(cell.count, 0)];
        }));
        const max = Math.max(1, ...cells.map(function (cell) {
            return number(cell.count, 0);
        }));
        const grid = document.createElement("div");
        grid.className = "heatmap-grid";
        grid.style.gridTemplateColumns =
            "minmax(96px, 1.3fr) repeat(" + buckets.length + ", minmax(20px, 1fr))";

        const blank = document.createElement("span");
        grid.appendChild(blank);
        buckets.forEach(function (bucket) {
            const label = document.createElement("span");
            label.className = "heatmap-hour";
            label.textContent = bucket.slice(0, 5);
            label.title = bucket + " UTC";
            grid.appendChild(label);
        });

        data.event_types.forEach(function (eventType) {
            const label = document.createElement("strong");
            label.className = "heatmap-label";
            label.textContent = eventType;
            grid.appendChild(label);
            buckets.forEach(function (bucket) {
                const count = lookup.get(eventType + "|" + bucket) || 0;
                const cell = document.createElement("span");
                cell.className = "heatmap-cell";
                cell.style.backgroundColor = count
                    ? "rgba(180, 86, 110, " + Math.max(0.12, count / max) + ")"
                    : "var(--surface)";
                cell.title = eventType + " · " + bucket + " UTC: " + count;
                cell.setAttribute("aria-label", cell.title);
                grid.appendChild(cell);
            });
        });

        const caption = document.createElement("p");
        caption.className = "analytics-legend";
        caption.textContent = "Event count by type and four-hour UTC bucket.";
        node.replaceChildren(grid, caption);
    }

    function renderClusters(data) {
        const node = document.getElementById("sessionClustering");
        if (!node) return;
        const sessions = Array.isArray(data.sessions) ? data.sessions : [];
        if (!sessions.length) {
            empty("sessionClustering", "No sessions are available for clustering.");
            return;
        }

        const width = 600;
        const height = 230;
        const left = 46;
        const right = 18;
        const top = 14;
        const bottom = 36;
        const plotWidth = width - left - right;
        const plotHeight = height - top - bottom;
        const maxWarnings = Math.max(1, ...sessions.map(function (item) {
            return number(item.features && item.features.warning_count, 0);
        }));
        const maxDuration = Math.max(1, ...sessions.map(function (item) {
            return number(item.features && item.features.duration_minutes, 0);
        }));
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 " + width + " " + height);
        svg.setAttribute("role", "img");
        svg.setAttribute("aria-label", "Session clusters by warnings and duration");
        svg.classList.add("cluster-chart");

        const axis = document.createElementNS(svg.namespaceURI, "path");
        axis.setAttribute(
            "d",
            "M" + left + " " + top + "V" + (top + plotHeight) + "H" + (width - right)
        );
        axis.setAttribute("fill", "none");
        axis.setAttribute("stroke", "currentColor");
        axis.setAttribute("stroke-width", "1");
        svg.appendChild(axis);

        const xLabel = document.createElementNS(svg.namespaceURI, "text");
        xLabel.setAttribute("x", String(left + plotWidth / 2));
        xLabel.setAttribute("y", String(height - 4));
        xLabel.setAttribute("text-anchor", "middle");
        xLabel.textContent = "Warning count";
        svg.appendChild(xLabel);

        const yLabel = document.createElementNS(svg.namespaceURI, "text");
        yLabel.setAttribute("x", "12");
        yLabel.setAttribute("y", String(top + plotHeight / 2));
        yLabel.setAttribute("text-anchor", "middle");
        yLabel.setAttribute("transform", "rotate(-90 12 " + (top + plotHeight / 2) + ")");
        yLabel.textContent = "Duration (minutes)";
        svg.appendChild(yLabel);

        sessions.forEach(function (item) {
            const features = item.features || {};
            const warningCount = Math.max(0, number(features.warning_count, 0));
            const duration = Math.max(0, number(features.duration_minutes, 0));
            const x = left + warningCount / maxWarnings * plotWidth;
            const y = top + plotHeight - duration / maxDuration * plotHeight;
            const clusterId = Math.max(0, number(item.cluster_id, 0));
            const circle = document.createElementNS(svg.namespaceURI, "circle");
            circle.setAttribute("cx", String(x));
            circle.setAttribute("cy", String(y));
            circle.setAttribute("r", "6");
            circle.setAttribute("fill", clusterColors[clusterId % clusterColors.length]);
            circle.setAttribute("stroke", "white");
            circle.setAttribute("stroke-width", "1.5");
            const title = document.createElementNS(svg.namespaceURI, "title");
            title.textContent = "Session " + item.session_id + " · Cluster " + clusterId +
                " · " + warningCount + " warnings · " + duration + " minutes";
            circle.appendChild(title);
            svg.appendChild(circle);
        });

        const summary = document.createElement("div");
        summary.className = "cluster-summary";
        (data.clusters || []).forEach(function (cluster) {
            const chip = document.createElement("span");
            chip.className = "cluster-chip";
            chip.textContent = "Cluster " + cluster.cluster_id + ": " +
                cluster.session_count + " sessions";
            chip.style.borderColor = clusterColors[
                number(cluster.cluster_id, 0) % clusterColors.length
            ];
            summary.appendChild(chip);
        });
        const note = document.createElement("p");
        note.className = "analytics-legend";
        note.textContent = data.note || "Clusters indicate similarity, not risk.";
        node.replaceChildren(svg, summary, note);
    }

    function renderCohorts(data) {
        const node = document.getElementById("cohortRisk");
        if (!node) return;
        const cohorts = Array.isArray(data.cohorts) ? data.cohorts : [];
        if (!cohorts.length) {
            empty("cohortRisk", "No scored cohorts are available yet.");
            return;
        }

        const rows = cohorts.map(function (cohort) {
            const row = document.createElement("div");
            row.className = "cohort-row";
            const heading = document.createElement("div");
            heading.className = "cohort-heading";
            const name = document.createElement("strong");
            name.textContent = cohort.exam_name || "Exam " + cohort.exam_id;
            const count = document.createElement("small");
            count.textContent = cohort.total_scored_sessions + " scored";
            heading.append(name, count);

            const bar = document.createElement("div");
            bar.className = "cohort-bar";
            bar.setAttribute("role", "img");
            bar.setAttribute("aria-label", name.textContent + " risk distribution");
            (cohort.risk_distribution || []).forEach(function (risk) {
                const segment = document.createElement("span");
                segment.className = "cohort-bar-segment";
                segment.style.width = Math.max(0, number(risk.percentage, 0)) + "%";
                segment.style.backgroundColor = riskColors[risk.risk_level] || "var(--muted)";
                segment.title = risk.risk_level + ": " + risk.count;
                bar.appendChild(segment);
            });

            const legend = document.createElement("p");
            legend.className = "analytics-legend";
            legend.textContent = (cohort.risk_distribution || []).map(function (risk) {
                return risk.risk_level + ": " + risk.count;
            }).join(" · ");
            row.append(heading, bar, legend);
            return row;
        });
        node.replaceChildren(...rows);
    }

    function renderResults(rows) {
        const body = document.getElementById("integrityResultsBody");
        if (!body) return;
        if (!Array.isArray(rows) || !rows.length) {
            const row = document.createElement("tr");
            const cell = document.createElement("td");
            cell.colSpan = 7;
            cell.textContent = "No integrity scores have been calculated yet.";
            row.appendChild(cell);
            body.replaceChildren(row);
            return;
        }

        const renderedRows = rows.map(function (item) {
            const row = document.createElement("tr");
            const score = number(item.integrity_score, NaN);
            const faceRatio = item.face_presence_ratio == null
                ? "Not recorded"
                : (number(item.face_presence_ratio, 0) * 100).toFixed(1) + "%";
            const values = [
                "Session " + item.session_id,
                item.student_name ? displayStudent(item.student_name) : "Student " + item.student_id,
                item.exam_name || "Exam " + item.exam_id,
                Number.isFinite(score) ? score.toFixed(2) + "/100" : "Unavailable"
            ];
            values.forEach(function (value) {
                const cell = document.createElement("td");
                cell.textContent = value;
                row.appendChild(cell);
            });

            const riskCell = document.createElement("td");
            const risk = document.createElement("span");
            risk.className = "risk-label risk-" +
                ({Low: "low", Medium: "medium", High: "high"}[item.risk_level] || "unknown");
            risk.textContent = item.risk_level || "Unavailable";
            riskCell.appendChild(risk);
            row.appendChild(riskCell);

            const faceCell = document.createElement("td");
            faceCell.textContent = faceRatio;
            const warningCell = document.createElement("td");
            warningCell.textContent = String(number(item.warning_count, 0));
            row.append(faceCell, warningCell);
            return row;
        });
        body.replaceChildren(...renderedRows);
    }

    function updateExamOptions(exams) {
        if (!filter) return;
        const selected = filter.value;
        const options = [new Option("All examinations", "")];
        (Array.isArray(exams) ? exams : []).forEach(function (exam) {
            options.push(new Option(
                exam.exam_name || "Exam " + exam.exam_id,
                String(exam.exam_id)
            ));
        });
        filter.replaceChildren(...options);
        if (options.some(function (option) { return option.value === selected; })) {
            filter.value = selected;
        }
    }

    // Registered names are shown nicely formatted when auth.js is loaded.
    function displayStudent(name) {
        return typeof displayName === "function" ? displayName(name) : String(name);
    }

    function updateStudentOptions(students) {
        if (!studentFilter) return;
        const selected = studentFilter.value;
        const options = [new Option("All students", "")];
        (Array.isArray(students) ? students : []).forEach(function (student) {
            const name = displayStudent(student.name || "Student " + student.student_id);
            // Show the email too, so two students with the same name can be told apart.
            const label = student.email && student.email !== student.name
                ? name + " (" + student.email + ")"
                : name;
            options.push(new Option(label, String(student.student_id)));
        });
        studentFilter.replaceChildren(...options);
        if (options.some(function (option) { return option.value === selected; })) {
            studentFilter.value = selected;
        }
    }

    function selectedStudentName() {
        if (!studentFilter || !studentFilter.value) return "";
        const option = studentFilter.options[studentFilter.selectedIndex];
        return option ? option.textContent : "";
    }

    async function load() {
        if (!token) {
            throw new Error("Please sign in as an examiner to view analytics.");
        }
        const params = new URLSearchParams();
        if (filter && filter.value) params.set("exam_id", filter.value);
        if (studentFilter && studentFilter.value) params.set("student_id", studentFilter.value);
        const suffix = params.toString() ? "?" + params.toString() : "";
        const response = await fetch(api + "/analytics/dashboard" + suffix, {
            headers: {Authorization: "Bearer " + token}
        });
        if (!response.ok) {
            throw new Error(
                "Analytics API returned " + response.status +
                ". Confirm the backend is running and your login is valid."
            );
        }
        const data = await response.json();
        updateStudentOptions(data.students);
        updateExamOptions(data.exams);
        renderSummary(data);
        renderDistribution(data.score_distribution);
        renderRiskDistribution(data.risk_distribution);
        renderHeatmap(data.event_heatmap);
        renderClusters(data.clustering);
        renderCohorts(data.cohort_risk);
        renderResults(data.session_scores);
        const studentName = selectedStudentName();
        let message = data.message || (
            data.scored_sessions + " scored of " + data.total_sessions + " sessions. " +
            "Scores are decision-support indicators and require human review."
        );
        if (studentName) {
            message = (data.total_sessions
                ? "Showing " + studentName + ". "
                : studentName + " has no exam sessions for this filter yet. ") + message;
        }
        setStatus(message, !data.scored_sessions);
    }

    function showError(error) {
        console.error(error);
        setStatus(error.message || "Analytics could not be loaded.", true);
        [
            "integrityDistribution",
            "riskDistribution",
            "eventHeatmap",
            "sessionClustering",
            "cohortRisk"
        ].forEach(function (id) {
            empty(id, "Analytics could not be loaded. Check the backend connection and try again.");
        });
        renderResults([]);
    }

    [filter, studentFilter].forEach(function (control) {
        if (control) {
            control.addEventListener("change", function () {
                load().catch(showError);
            });
        }
    });
    load().catch(showError);
})();
