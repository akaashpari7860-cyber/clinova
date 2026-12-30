/* Clinova Nurse Handover Notes Page (Phase 13) */

let notesUser = null;
let activeCaseId = "";

async function loadNotes(caseId) {
  activeCaseId = caseId;
  showMessage("notesError", "", "");
  const header = document.getElementById("caseHeader");
  const list = document.getElementById("notesList");

  if (!caseId) {
    header.innerHTML = "";
    list.innerHTML = '<div class="alert alert-info">No cases visible to your role yet.</div>';
    return;
  }

  list.innerHTML = '<p class="muted">Loading handover notes...</p>';
  try {
    const data = await apiFetch(`/api/cases/${encodeURIComponent(caseId)}/nurse-notes`);
    const c = data.case;
    const al = data.allergy_info || {};
    const sevCls = c.final_severity === "high" ? "danger" : c.final_severity === "medium" ? "warn" : "ok";

    header.innerHTML = `
      ${al.has_allergy ? `<div class="alert alert-error"><strong>⚠ ${escapeHtml(al.allergy_warning)}</strong></div>` : ""}
      <div class="chips">
        <span class="chip info">${escapeHtml(c.case_code)}</span>
        <span class="chip ${sevCls}">Priority: ${escapeHtml((c.final_severity || "").toUpperCase())}</span>
        <span class="chip">${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</span>
        <span class="chip">${escapeHtml(c.injury_type)}</span>
      </div>
    `;

    const notes = data.notes || [];
    if (!notes.length) {
      list.innerHTML = '<div class="alert alert-info">No nurse handover notes recorded for this patient yet.</div>';
      return;
    }

    list.innerHTML = notes
      .map(
        (n) => `
        <div class="timeline-item">
          <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:4px">
            <div>
              <span class="chip info">${escapeHtml(n.shift)}</span>
              <strong style="margin-left:6px">${escapeHtml(n.author_name || "Staff")}</strong>
            </div>
            <span class="muted">${escapeHtml(formatDateTime(n.created_at))}</span>
          </div>
          <p style="margin:6px 0 4px">${escapeHtml(n.summary)}</p>
          ${
            n.watch_items
              ? `<div class="alert alert-warn" style="margin:6px 0 0;padding:8px 10px"><strong>Watch next:</strong> ${escapeHtml(n.watch_items)}</div>`
              : ""
          }
        </div>`
      )
      .join("");
  } catch (err) {
    showMessage("notesError", "error", err.message);
    list.innerHTML = '<p class="muted">Could not load handover notes.</p>';
  }
}

document.getElementById("caseSelect").addEventListener("change", (e) => {
  loadNotes(e.target.value);
});

document.getElementById("noteForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!activeCaseId) {
    showMessage("noteFormMsg", "error", "Please select a patient case first.");
    return;
  }
  const btn = document.getElementById("saveNoteBtn");
  btn.disabled = true;
  showMessage("noteFormMsg", "info", "Saving nurse handover note...");
  try {
    await apiFetch(`/api/cases/${encodeURIComponent(activeCaseId)}/nurse-notes`, {
      method: "POST",
      body: JSON.stringify({
        shift: document.getElementById("noteShift").value,
        summary: document.getElementById("noteSummary").value.trim(),
        watch_items: document.getElementById("noteWatch").value.trim(),
      }),
    });
    document.getElementById("noteForm").reset();
    showMessage("noteFormMsg", "ok", "Nurse handover note saved.");
    await loadNotes(activeCaseId);
  } catch (err) {
    showMessage("noteFormMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  notesUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!notesUser) return;
  document.getElementById("who").textContent =
    `${notesUser.full_name || notesUser.email} · ${roleLabel(notesUser.role)}`;

  const urlCaseId = new URLSearchParams(window.location.search).get("case_id") || "";
  try {
    const cases = await apiFetch("/api/cases");
    const sel = document.getElementById("caseSelect");
    if (!cases.length) {
      sel.innerHTML = '<option value="">No cases visible</option>';
      loadNotes("");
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
    await loadNotes(sel.value);
  } catch (err) {
    showMessage("notesError", "error", err.message);
  }
})();
