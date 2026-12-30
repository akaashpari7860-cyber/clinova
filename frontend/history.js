/* Clinova Patient History Page (Phase 11) */

let histUser = null;
let selectedCaseId = "";

function renderEntryList(containerId, items, emptyText, badgeCls) {
  const el = document.getElementById(containerId);
  if (!items || !items.length) {
    el.innerHTML = `<p class="muted">${escapeHtml(emptyText)}</p>`;
    return;
  }
  el.innerHTML = items
    .map(
      (item) => `
      <div class="timeline-item ${badgeCls || ""}">
        <strong>${escapeHtml(item.title)}</strong>
        ${item.recorded_at ? `<span class="chip" style="margin-left:6px">${escapeHtml(item.recorded_at)}</span>` : ""}
        ${item.details ? `<div class="muted" style="margin-top:3px">${escapeHtml(item.details)}</div>` : ""}
      </div>`
    )
    .join("");
}

async function loadHistory(caseId) {
  selectedCaseId = caseId;
  showMessage("histError", "", "");
  if (!caseId) {
    document.getElementById("patientSummary").innerHTML =
      '<div class="alert alert-info">No patient case available to display.</div>';
    document.getElementById("allergiesBox").innerHTML = '<p class="muted">—</p>';
    document.getElementById("medicinesBox").innerHTML = '<p class="muted">—</p>';
    document.getElementById("visitsBox").innerHTML = '<p class="muted">—</p>';
    return;
  }

  try {
    const data = await apiFetch(`/api/cases/${encodeURIComponent(caseId)}/history`);
    const c = data.case;
    const sevCls = c.final_severity === "high" ? "danger" : c.final_severity === "medium" ? "warn" : "ok";

    document.getElementById("patientSummary").innerHTML = `
      <div class="chips" style="margin-bottom:8px">
        <span class="chip info">${escapeHtml(c.case_code)}</span>
        <span class="chip ${sevCls}">Priority: ${escapeHtml((c.final_severity || "").toUpperCase())}</span>
        <span class="chip">Blood: ${escapeHtml(c.blood_group)}</span>
        <span class="chip">Status: ${escapeHtml(c.status)}</span>
      </div>
      <p style="margin:6px 0 0"><strong>${escapeHtml(c.patient_name)}</strong> (${escapeHtml(c.age)} yrs, ${escapeHtml(c.sex)}) · ${escapeHtml(c.injury_type)}</p>
    `;

    // Allergies: show intake warning banner + structured allergy entries
    const allergyEl = document.getElementById("allergiesBox");
    const intakeAlert = data.allergy_info && data.allergy_info.has_allergy
      ? `<div class="alert alert-error"><strong>${escapeHtml(data.allergy_info.allergy_warning)}</strong></div>`
      : "";
    if (!intakeAlert && (!data.allergies || !data.allergies.length)) {
      allergyEl.innerHTML = '<p class="muted">No allergies recorded.</p>';
    } else {
      allergyEl.innerHTML =
        intakeAlert +
        (data.allergies || [])
          .map(
            (a) => `
            <div class="timeline-item error">
              <strong>${escapeHtml(a.title)}</strong>
              ${a.recorded_at ? `<span class="chip danger" style="margin-left:6px">${escapeHtml(a.recorded_at)}</span>` : ""}
              ${a.details ? `<div class="muted" style="margin-top:3px">${escapeHtml(a.details)}</div>` : ""}
            </div>`
          )
          .join("");
    }

    renderEntryList("medicinesBox", data.medicines, "No medicines recorded.", "");
    renderEntryList("visitsBox", data.visits, "No past visits recorded.", "");
  } catch (err) {
    showMessage("histError", "error", err.message);
  }
}

document.getElementById("caseSelect").addEventListener("change", (e) => {
  loadHistory(e.target.value);
});

document.getElementById("addEntryForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedCaseId) {
    showMessage("addEntryMsg", "error", "Select a patient case first.");
    return;
  }
  const btn = document.getElementById("saveEntryBtn");
  btn.disabled = true;
  showMessage("addEntryMsg", "info", "Saving history entry...");
  try {
    await apiFetch(`/api/cases/${encodeURIComponent(selectedCaseId)}/history`, {
      method: "POST",
      body: JSON.stringify({
        entry_type: document.getElementById("entryType").value,
        title: document.getElementById("entryTitle").value.trim(),
        recorded_at: document.getElementById("entryDate").value.trim(),
        details: document.getElementById("entryDetails").value.trim(),
      }),
    });
    document.getElementById("addEntryForm").reset();
    showMessage("addEntryMsg", "ok", "Added to patient history.");
    await loadHistory(selectedCaseId);
  } catch (err) {
    showMessage("addEntryMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  histUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin", "patient"]);
  if (!histUser) return;
  document.getElementById("who").textContent =
    `${histUser.full_name || histUser.email} · ${roleLabel(histUser.role)}`;

  const urlCaseId = new URLSearchParams(window.location.search).get("case_id") || "";

  if (histUser.role === "patient") {
    document.getElementById("backPatientLink").classList.remove("hidden");
    try {
      const portal = await apiFetch("/api/patient/me");
      if (!portal.linked) {
        loadHistory("");
        return;
      }
      await loadHistory(portal.case.id);
    } catch (err) {
      showMessage("histError", "error", err.message);
    }
    return;
  }

  // Staff roles
  document.getElementById("backStaffLink").classList.remove("hidden");
  document.getElementById("casePickerCard").classList.remove("hidden");
  document.getElementById("addEntryCard").classList.remove("hidden");

  try {
    const cases = await apiFetch("/api/cases");
    const sel = document.getElementById("caseSelect");
    if (!cases.length) {
      sel.innerHTML = '<option value="">No cases visible to your role</option>';
      loadHistory("");
      return;
    }
    sel.innerHTML = cases
      .map(
        (c) =>
          `<option value="${escapeHtml(c.id)}">${escapeHtml(c.case_code)} — ${escapeHtml(c.patient_name)} (${escapeHtml(c.injury_type)})</option>`
      )
      .join("");
    if (urlCaseId && cases.some((c) => c.id === urlCaseId)) {
      sel.value = urlCaseId;
    }
    await loadHistory(sel.value);
  } catch (err) {
    showMessage("histError", "error", err.message);
  }
})();
