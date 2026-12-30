/* Clinova Emergency Queue Page (Phase 12) */

let qUser = null;

function sevBadge(sev, score, manual) {
  const cls = sev === "high" ? "danger" : sev === "medium" ? "warn" : "ok";
  const sub = manual ? "Manual" : score !== null && score !== undefined ? `NEWS2 ${score}` : "";
  return `<span class="chip ${cls}">${escapeHtml((sev || "").toUpperCase())}</span>${
    sub ? `<div class="muted">${escapeHtml(sub)}</div>` : ""
  }`;
}

async function loadQueue() {
  showMessage("queueMsg", "", "");
  const hid = document.getElementById("qHospital").value;
  const sev = document.getElementById("qSeverity").value;
  const params = new URLSearchParams();
  if (hid) params.set("hospital_id", hid);
  if (sev) params.set("severity", sev);
  const qs = params.toString() ? "?" + params.toString() : "";

  try {
    const data = await apiFetch("/api/queue" + qs);
    document.getElementById("qTotal").textContent = data.counts.total;
    document.getElementById("qHigh").textContent = data.counts.high;
    document.getElementById("qMed").textContent = data.counts.medium;
    document.getElementById("qLow").textContent = data.counts.low;

    const box = document.getElementById("queueTable");
    const rows = data.queue || [];
    if (!rows.length) {
      box.innerHTML = '<div class="alert alert-info">No active patients in this emergency queue right now.</div>';
      return;
    }

    box.innerHTML = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Priority</th>
              <th>Patient (Fake)</th>
              <th>Injury &amp; Blood</th>
              <th>Hospital</th>
              <th>Status / Wait</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map((c) => {
                const hasAllergy =
                  c.allergies &&
                  !["none", "none known", "nkda", "n/a"].includes(c.allergies.trim().toLowerCase());
                const canArrive = c.status === "accepted" || c.status === "en_route";
                return `
                  <tr>
                    <td><strong>#${c.queue_position}</strong></td>
                    <td>${sevBadge(c.final_severity, c.news2_score, c.manual_assessment_required)}</td>
                    <td>
                      <strong>${escapeHtml(c.case_code)}</strong>
                      <div>${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</div>
                      ${hasAllergy ? `<span class="chip danger" style="margin-top:3px">Allergy: ${escapeHtml(c.allergies)}</span>` : ""}
                    </td>
                    <td>
                      ${escapeHtml(c.injury_type)}
                      <div class="muted">Blood: ${escapeHtml(c.blood_group)}${c.needs_blood ? " · Bleeding" : ""}</div>
                    </td>
                    <td>${
                      c.status === "manual_control_room"
                        ? '<span class="chip danger">CALL CONTROL ROOM</span>'
                        : escapeHtml(c.assigned_hospital_name || "Pending")
                    }</td>
                    <td>
                      <span class="chip">${escapeHtml(c.status)}</span>
                      <div class="muted">Waiting ${c.wait_minutes} min</div>
                    </td>
                    <td>
                      <div class="nav-actions" style="gap:6px">
                        <a href="notes.html?case_id=${encodeURIComponent(c.id)}" class="btn btn-secondary btn-sm">Notes</a>
                        <a href="history.html?case_id=${encodeURIComponent(c.id)}" class="btn btn-secondary btn-sm">History</a>
                        ${
                          canArrive
                            ? `<button type="button" class="btn-sm" data-arrive-id="${escapeHtml(c.id)}">Mark Arrived</button>`
                            : ""
                        }
                      </div>
                    </td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>`;
  } catch (err) {
    showMessage("queueMsg", "error", err.message);
  }
}

document.getElementById("queueTable").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-arrive-id]");
  if (!btn) return;
  btn.disabled = true;
  showMessage("queueMsg", "info", "Marking patient arrived at ER...");
  try {
    await apiFetch(`/api/cases/${encodeURIComponent(btn.dataset.arriveId)}/arrive`, {
      method: "POST",
    });
    showMessage("queueMsg", "ok", "Patient marked ARRIVED at ER.");
    await loadQueue();
  } catch (err) {
    showMessage("queueMsg", "error", err.message);
    await loadQueue();
  }
});

document.getElementById("qHospital").addEventListener("change", loadQueue);
document.getElementById("qSeverity").addEventListener("change", loadQueue);
document.getElementById("refreshBtn").addEventListener("click", loadQueue);
document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  qUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!qUser) return;
  document.getElementById("who").textContent =
    `${qUser.full_name || qUser.email} · ${roleLabel(qUser.role)}`;

  try {
    const hospitals = await apiFetch("/api/hospitals");
    const sel = document.getElementById("qHospital");
    if (qUser.role === "doctor" || qUser.role === "hospital_admin") {
      const own = hospitals.find((h) => h.id === qUser.hospital_id);
      sel.innerHTML = own
        ? `<option value="${escapeHtml(own.id)}">${escapeHtml(own.name)} (Your Hospital)</option>`
        : '<option value="">Your Hospital</option>';
      sel.disabled = true;
    } else {
      sel.innerHTML =
        '<option value="">All Hospitals</option>' +
        hospitals.map((h) => `<option value="${escapeHtml(h.id)}">${escapeHtml(h.name)}</option>`).join("");
    }
    await loadQueue();
    setInterval(loadQueue, 10000);
  } catch (err) {
    showMessage("queueMsg", "error", err.message);
  }
})();
