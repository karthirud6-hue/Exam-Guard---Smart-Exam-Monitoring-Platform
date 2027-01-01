// Keeps the browser's exam data in step with the backend, per logged-in user.
//
// The pages read and write familiar localStorage keys ("examinations",
// "examResults", ...). This script runs before them (right after auth.js)
// and fills those keys from the server for whoever is logged in:
//
//   - a student gets only the exams assigned to them and only their own results;
//   - examiners and admins get every exam, every result and the registered students.
//
// When an examiner or admin page saves "examinations", the change is sent to
// the server, so it reaches students on any computer.
//
// The requests are synchronous on purpose: the page scripts read localStorage
// as soon as they run, so the data has to be in place before they start.

(function () {
    const token = getToken();
    const role = getRole();

    const originalSetItem = Storage.prototype.setItem;
    const state = { ok: false };

    function writeLocal(key, value) {
        originalSetItem.call(localStorage, key, JSON.stringify(value));
    }

    function readLocal(key, fallback) {
        try {
            const value = JSON.parse(localStorage.getItem(key));
            return value === null || value === undefined ? fallback : value;
        } catch (e) {
            return fallback;
        }
    }

    function request(method, path, body) {
        const xhr = new XMLHttpRequest();
        xhr.open(method, API_BASE + path, false);
        xhr.setRequestHeader("Authorization", "Bearer " + token);
        if (body !== undefined) {
            xhr.setRequestHeader("Content-Type", "application/json");
        }
        xhr.send(body === undefined ? null : JSON.stringify(body));

        if (xhr.status < 200 || xhr.status >= 300) {
            throw new Error(method + " " + path + " failed with status " + xhr.status);
        }
        return xhr.responseText ? JSON.parse(xhr.responseText) : null;
    }

    // Every exam needs a numeric id: the server and the monitoring sessions use it.
    function withIds(exams) {
        let changed = false;
        let next = Date.now();
        const used = new Set();
        exams.forEach(function (exam) {
            if (!exam || typeof exam !== "object") return;
            const id = Number(exam.id);
            if (!Number.isFinite(id) || id <= 0 || used.has(id)) {
                while (used.has(next)) next++;
                exam.id = next;
                changed = true;
            } else {
                exam.id = id;
            }
            used.add(exam.id);
        });
        return { exams: exams.filter(Boolean), changed: changed };
    }

    function clearStudentData() {
        writeLocal("examinations", []);
        writeLocal("examResults", []);
        writeLocal("examScores", []);
        writeLocal("completedAttempts", 0);
    }

    function pull() {
        let exams = request("GET", "/store/exams");

        // Exams created before the server store existed live only in this
        // browser. Keep a copy before a student's list replaces them, so the
        // first examiner or admin login can still upload them.
        if (!localStorage.getItem("egServerImportDone")
            && !localStorage.getItem("egLocalCatalogBackup")) {
            const original = readLocal("examinations", []);
            if (Array.isArray(original) && original.length > 0) {
                writeLocal("egLocalCatalogBackup", original);
            }
        }

        if (role !== "student") {
            // One-time import: upload this browser's old exams if the server has none.
            const local = readLocal("egLocalCatalogBackup", null)
                || readLocal("examinations", []);
            if (exams.length === 0 && Array.isArray(local) && local.length > 0
                && !localStorage.getItem("egServerImportDone")) {
                const fixed = withIds(local).exams;
                request("PUT", "/store/exams", fixed);
                exams = fixed;
            }
            originalSetItem.call(localStorage, "egServerImportDone", "1");
            localStorage.removeItem("egLocalCatalogBackup");
        }

        writeLocal("examinations", exams);

        const results = request("GET", "/store/results");
        writeLocal("examResults", results);

        if (role === "student") {
            writeLocal("examScores", results);
            writeLocal("completedAttempts", results.length);
        } else {
            // Registered students first, then any added by hand on this browser.
            const registered = request("GET", "/store/students");
            const known = new Set(registered.map(function (s) {
                return String(s.email).toLowerCase();
            }));
            const manual = readLocal("studentUsers", []).filter(function (s) {
                return s && s.email && !s.registered
                    && !known.has(String(s.email).toLowerCase());
            });
            writeLocal("studentUsers", registered.concat(manual));
        }
    }

    if (token && role) {
        try {
            pull();
            state.ok = true;
        } catch (error) {
            console.error("Exam Guard: could not load data from the server.", error);
            // Never show a student another user's cached data.
            if (role === "student") clearStudentData();
        }
    }

    // Send examiner and admin changes to the exam catalogue to the server.
    Storage.prototype.setItem = function (key, value) {
        if (this !== localStorage || key !== "examinations"
            || !state.ok || role === "student") {
            return originalSetItem.call(this, key, value);
        }

        let exams;
        try {
            exams = JSON.parse(value);
        } catch (e) {
            return originalSetItem.call(this, key, value);
        }
        if (!Array.isArray(exams)) {
            return originalSetItem.call(this, key, value);
        }

        const fixed = withIds(exams);
        const stored = fixed.changed ? JSON.stringify(fixed.exams) : value;
        originalSetItem.call(this, key, stored);

        try {
            request("PUT", "/store/exams", fixed.exams);
        } catch (error) {
            console.error("Exam Guard: could not save examinations to the server.", error);
            alert("This change could not be saved to the server, so students will not see it. " +
                "Check that the backend is running, then try again.");
        }
    };

    window.ExamDataSync = {
        isSynced: function () {
            return state.ok;
        },

        // Save a finished exam's result under the logged-in student.
        saveResult: function (result) {
            if (!token || role !== "student") return false;
            try {
                request("POST", "/store/results", result);
                return true;
            } catch (error) {
                console.error("Exam Guard: could not save the result to the server.", error);
                return false;
            }
        }
    };
})();
