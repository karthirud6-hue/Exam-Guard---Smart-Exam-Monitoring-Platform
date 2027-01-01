// Shared authentication helpers for Exam Guard.
//
// Where the backend API is:
// - Local development (pages served on port 5500/5501, or opened as files):
//   the API runs on port 8000 of the same host.
// - Served from one domain (pages at /, API at /api): the web server sends /api/...
//   to the backend, so the API is <this site>/api. Same origin: no CORS, and
//   https/wss are used automatically.
const API_BASE = (function () {
    const devPorts = ["5500", "5501"];
    if (location.protocol === "file:" || devPorts.indexOf(location.port) !== -1) {
        return "http://" + (location.hostname || "127.0.0.1") + ":8000";
    }
    return location.origin + "/api";
})();

const ROLE_HOME = {
    student: "dashboard.html",
    examiner: "Examiner.html",
    admin: "Admin.html"
};

function getToken() {
    return sessionStorage.getItem("accessToken");
}

function getRole() {
    return sessionStorage.getItem("userRole");
}

function saveSession(token, role, username) {
    sessionStorage.setItem("accessToken", token);
    sessionStorage.setItem("userRole", role);
    sessionStorage.setItem("username", username);
}

function clearSession() {
    sessionStorage.removeItem("accessToken");
    sessionStorage.removeItem("userRole");
    sessionStorage.removeItem("username");
}

function logout() {
    clearSession();
    window.location.href = "login.html";
}

// Format a stored name for display:
// "PRIYA" or "arjun kumar" -> "Priya", "Arjun Kumar".
function displayName(name) {
    name = String(name || "").trim().replace(/\s+/g, " ");
    if (name === name.toUpperCase() || name === name.toLowerCase()) {
        name = name.toLowerCase().replace(/(^|[\s'-])\S/g, function (c) {
            return c.toUpperCase();
        });
    }
    return name;
}

// Replace a page heading with "Welcome back, <the user's registered name>".
// Falls back to the username, never to an email address; with neither, the
// heading keeps its original text.
function greetUser(elementId) {
    const role = getRole();
    const heading = document.getElementById(elementId);
    if (!heading || !role) return;

    fetch(API_BASE + "/" + role + "/dashboard", {
        headers: { "Authorization": "Bearer " + getToken() }
    })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
            if (!data) return;
            const name = data.full_name
                || (data.user && !String(data.user).includes("@") ? data.user : "");
            if (name) {
                heading.textContent = "Welcome back, " + displayName(name);
            }
        })
        .catch(function () { /* keep the original heading */ });
}

// Protect a page: only the given roles may view it.
// The page is hidden until the backend confirms the token.
function requireRole(...allowedRoles) {

    document.documentElement.style.visibility = "hidden";

    const token = getToken();
    const role = getRole();

    if (!token || !role) {
        logout();
        return;
    }

    if (!allowedRoles.includes(role)) {
        alert("You are not authorized to access this page.");
        window.location.href = ROLE_HOME[role] || "login.html";
        return;
    }

    // The backend checks the token's signature, expiry and role.
    fetch(API_BASE + "/" + role + "/dashboard", {
        headers: { "Authorization": "Bearer " + token }
    })
        .then(function (response) {
            if (!response.ok) {
                throw new Error("Session invalid");
            }
            document.documentElement.style.visibility = "";
        })
        .catch(function () {
            alert("Your session has expired or the server is unreachable. Please log in again.");
            logout();
        });
}
