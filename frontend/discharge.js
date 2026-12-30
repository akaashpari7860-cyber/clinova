/* Clinova Discharge Summary Page (Phase 14) */

let disUser = null;
let currentCaseId = "";

async function loadDischargeCase(caseId) {
  currentCaseId = caseId;
  showMessage("disError", "", "");
  const meta = document.getElementById("caseMeta");
  const existingCard = document.getElementById("existingSummaryCard");
  const existingBox = document.getElementById("existingSummaryBox");

  if (!caseId) {
    meta.innerHTML = '<div class="alert alert-info">No patient cases available for your role.</div>';
    existingCard.style.display = "none";
    return;
  }

  try {
    const data = await apiFetch(`/api/cases/${encodeURIComponent(caseId)}/discharge-summary`);
    const c = data.case;
    const sevCls = c.final_severity === "high" ? "danger" : c.final_severity === "medium" ? "warn" : "ok";
    meta.innerHTML = `
      <div class="chips">
        <span class="chip info">${escapeHtml(c.case_code)}</span>
        <span class="chip ${sevCls}">Priority: ${escapeHtml((c.final_severity || "").toUpperCase())}</span>
        <span class="chip">Status: ${escapeHtml(c.status)}</span>
        <span class="chip">${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</span>
        <span class="chip">${escapeHtml(c.injury_type)}</span>
      </div>
    `;

    if (data.summary) {
      const s = data.summary;
      existingCard.style.display = "block";
      existingBox.innerHTML = `
        <div class="alert alert-ok">
          <strong>Discharged (${escapeHtml(s.outcome)})</strong> · Bed &amp; hospital resources freed.
        </div>
        <p><strong>Summary:</strong> ${escapeHtml(s.summary_text)}</p>
        ${s.follow_up_instructions ? `<p><strong>Follow-up:</strong> ${escapeHtml(s.follow_up_instructions)}</p>` : ""}
        <p class="muted">Signed by ${escapeHtml(s.discharged_by_name || "Staff")} · ${escapeHtml(formatDateTime(s.created_at))}</p>
        <div class="nav-actions" style="margin-top:10px">
          <a href="beds.html" class="btn btn-secondary btn-sm">Check Freed Bed on Bed Map</a>
          <a href="dashboard.html" class="btn btn-secondary btn-sm">Back to Dashboard</a>
        </div>
      `;
    } else {
      existingCard.style.display = "none";
    }
  } catch (err) {
    showMessage("disError", "error", err.message);
  }
}

document.getElementById("caseSelect").addEventListener("change", (e) => {
  showMessage("disFormMsg", "", "");
  loadDischargeCase(e.target.value);
});

document.getElementById("dischargeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!currentCaseId) {
    showMessage("disFormMsg", "error", "Please select a patient case first.");
    return;
  }
  const btn = document.getElementById("saveDisBtn");
  btn.disabled = true;
  showMessage("disFormMsg", "info", "Saving discharge summary and freeing reserved bed...");
  try {
    const res = await apiFetch(`/api/cases/${encodeURIComponent(currentCaseId)}/discharge-summary`, {
      method: "POST",
      body: JSON.stringify({
        outcome: document.getElementById("disOutcome").value,
        summary_text: document.getElementById("disSummary").value.trim(),
        follow_up_instructions: document.getElementById("disFollowUp").value.trim(),
      }),
    });
    const relCount = res.release ? res.release.released_reservations : 0;
    showMessage(
      "disFormMsg",
      "ok",
      `Discharge summary saved! Case marked DISCHARGED and ${relCount} hospital reservation(s) released.`
    );
    document.getElementById("dischargeForm").reset();
    await loadDischargeCase(currentCaseId);
  } catch (err) {
    showMessage("disFormMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  disUser = await requireAuth(["doctor", "hospital_admin", "super_admin"]);
  if (!disUser) return;
  document.getElementById("who").textContent =
    `${disUser.full_name || disUser.email} · ${roleLabel(disUser.role)}`;

  const urlCaseId = new URLSearchParams(window.location.search).get("case_id") || "";
  try {
    const cases = await apiFetch("/api/cases");
    const sel = document.getElementById("caseSelect");
    if (!cases.length) {
      sel.innerHTML = '<option value="">No cases visible</option>';
      loadDischargeCase("");
      return;
    }
    sel.innerHTML = cases
      .map(
        (c) =>
          `<option value="${escapeHtml(c.id)}">${escapeHtml(c.case_code)} — ${escapeHtml(c.patient_name)} (${escapeHtml(c.status)})</option>`
      )
      .join("");
    if (urlCaseId && cases.some((c) => c.id === urlCaseId)) {
      sel.value = urlCaseId;
    }
    await loadDischargeCase(sel.value);
  } catch (err) {
    showMessage("disError", "error", err.message);
  }
})();
