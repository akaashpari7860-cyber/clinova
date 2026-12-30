/* Shared Clinova frontend helpers */

const TOKEN_KEY = "clinova_access_token";
const USER_KEY = "clinova_user";

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

function saveSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

function homeForRole(role) {
  if (role === "patient") return "patient.html";
  return "dashboard.html";
}

function logout() {
  clearSession();
  window.location.href = "login.html";
}

function formatDateTime(iso) {
  if (!iso) return "Not recorded";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return String(iso);
  return dt.toLocaleString();
}

function showMessage(elId, type, text) {
  const el = document.getElementById(elId);
  if (!el) return;
  if (!text) {
    el.innerHTML = "";
    return;
  }
  el.innerHTML = `<div class="alert alert-${escapeHtml(type)}">${escapeHtml(text)}</div>`;
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const token = getToken();
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }

  let resp;
  try {
    resp = await fetch(path, { ...options, headers });
  } catch (err) {
    throw new Error(
      "Cannot reach the Clinova server. Check your connection, or switch to Manual Control Room fallback (108)."
    );
  }

  let data = null;
  try {
    data = await resp.json();
  } catch (_) {
    data = null;
  }

  if (resp.status === 401 && !path.startsWith("/api/auth/login")) {
    clearSession();
    if (!window.location.pathname.endsWith("/index.html") && window.location.pathname !== "/") {
      window.location.href = "login.html";
    }
    throw new Error("Session expired. Please log in again.");
  }

  if (resp.status === 429) {
    const retry = resp.headers.get("Retry-After");
    throw new Error(
      (data && data.detail) ||
        `Too many requests. Please wait ${retry || "a few"} seconds and try again.`
    );
  }

  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    if (data && data.detail) {
      if (Array.isArray(data.detail)) {
        msg = data.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      } else {
        msg = String(data.detail);
      }
    }
    throw new Error(msg);
  }
  return data;
}

async function requireAuth(allowedRoles) {
  if (!getToken()) {
    window.location.href = "login.html";
    return null;
  }
  try {
    const user = await apiFetch("/api/auth/me");
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    if (allowedRoles && !allowedRoles.includes(user.role)) {
      window.location.href = homeForRole(user.role);
      return null;
    }
    return user;
  } catch (_) {
    clearSession();
    window.location.href = "login.html";
    return null;
  }
}

function roleLabel(role) {
  const map = {
    ambulance: "Ambulance Staff",
    doctor: "Doctor",
    hospital_admin: "Hospital Admin",
    super_admin: "Super Admin",
    patient: "Patient",
  };
  return map[role] || role;
}
