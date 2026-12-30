/* Clinova Ambulance Intake Page (Phase 3) */

let ambUser = null;
let hospitalsById = {};

function syncPregnancyToggle() {
  const sex = document.getElementById("sex").value;
  const preg = document.getElementById("isPregnant");
  if (sex === "male") {
    preg.checked = false;
    preg.disabled = true;
  } else {
    preg.disabled = false;
  }
}

function parseOptionalInt(id) {
  const raw = document.getElementById(id).value.trim();
  if (raw === "") return null;
  const num = Number(raw);
  return Number.isFinite(num) ? Math.trunc(num) : NaN;
}

function parseOptionalFloat(id) {
  const raw = document.getElementById(id).value.trim();
  if (raw === "") return null;
  const num = Number(raw);
  return Number.isFinite(num) ? num : NaN;
}

function clientValidate(payload) {
  if (!payload.patient_name) return "Patient name is required.";
  if (!Number.isInteger(payload.age) || payload.age < 0 || payload.age > 130) {
    return "Age must be a whole number between 0 and 130.";
  }
  if (payload.is_pregnant && (payload.sex === "male" || payload.age < 10 || payload.age > 65)) {
    return "Pregnancy can only be selected for non-male patients aged 10 to 65.";
  }
  if (!payload.pickup_address) return "Pickup address is required.";
  if (!Number.isFinite(payload.pickup_lat) || payload.pickup_lat < -90 || payload.pickup_lat > 90) {
    return "Latitude must be between -90 and 90.";
  }
  if (!Number.isFinite(payload.pickup_lng) || payload.pickup_lng < -180 || payload.pickup_lng > 180) {
    return "Longitude must be between -180 and 180.";
  }
  if (payload.respiratory_rate !== null && (payload.respiratory_rate < 1 || payload.respiratory_rate > 80)) {
    return "Breathing rate must be between 1 and 80 breaths/min.";
  }
  if (payload.spo2 !== null && (payload.spo2 < 30 || payload.spo2 > 100)) {
    return "SpO2 must be between 30% and 100%.";
  }
  if (payload.systolic_bp !== null && (payload.systolic_bp < 30 || payload.systolic_bp > 300)) {
    return "Systolic BP must be between 30 and 300 mmHg.";
  }
  if (payload.heart_rate !== null && (payload.heart_rate < 15 || payload.heart_rate > 260)) {
    return "Heart rate must be between 15 and 260 bpm.";
  }
  if (payload.temperature_c !== null && (payload.temperature_c < 25.0 || payload.temperature_c > 45.0)) {
    return "Temperature must be in °C between 25.0 and 45.0 (not °F).";
  }
  return "";
}

function severityChipClass(sev) {
  if (sev === "high") return "danger";
  if (sev === "medium") return "warn";
  if (sev === "low") return "ok";
  return "";
}

function renderSelectedCase(detail) {
  const card = document.getElementById("selectedCaseCard");
  const box = document.getElementById("selectedCaseContent");
  const c = detail.case;
  const triage = detail.triage || {};
  const events = detail.events || [];
  const breakdown = triage.breakdown || {};
  card.style.display = "block";

  const vitalChip = (label, key, val, unit = "") => {
    const pts = breakdown[key];
    const ptsText = pts === null || pts === undefined ? "" : ` (+${pts})`;
    const cls = pts === 3 ? "danger" : pts === 2 ? "warn" : "";
    return `<span class="chip ${cls}">${escapeHtml(label)}: <strong>${val === null || val === undefined ? "Missing" : escapeHtml(val) + unit}</strong>${escapeHtml(ptsText)}</span>`;
  };

  const scoreLabel =
    c.manual_assessment_required
      ? "Manual Assessment Required"
      : c.news2_score === null || c.news2_score === undefined
      ? "Not scored"
      : `NEWS2 Score: ${c.news2_score}`;

  const bannerCls =
    c.final_severity === "high"
      ? "alert-error"
      : c.final_severity === "medium"
      ? "alert-warn"
      : "alert-ok";

  const raiseOptions = [];
  if (c.final_severity === "low") {
    raiseOptions.push('<option value="medium">Raise to MEDIUM</option>');
    raiseOptions.push('<option value="high">Raise to HIGH</option>');
  } else if (c.final_severity === "medium") {
    raiseOptions.push('<option value="high">Raise to HIGH</option>');
  }

  const overrideHtml = raiseOptions.length
    ? `
      <form id="raiseSeverityForm" data-case-id="${escapeHtml(c.id)}" style="margin:14px 0;padding:14px;border:1px solid var(--border);border-radius:12px;background:var(--bg)">
        <h3 style="margin-bottom:6px">Clinical Priority Override (Raise Only)</h3>
        <p class="muted" style="margin-top:0">Staff can raise severity if the patient looks worse clinically. Severity can never be lowered.</p>
        <div id="overrideMsg"></div>
        <div class="form-grid">
          <div class="form-row" style="margin-bottom:0">
            <label for="raiseLevel">New Priority</label>
            <select id="raiseLevel">${raiseOptions.join("")}</select>
          </div>
          <div class="form-row" style="margin-bottom:0">
            <label for="raiseReason">Reason *</label>
            <input id="raiseReason" type="text" required minlength="3" maxlength="240" placeholder="e.g., Rapid deterioration / severe pain">
          </div>
        </div>
        <button type="submit" class="btn-sm" style="margin-top:10px" id="raiseBtn">Raise Priority</button>
      </form>`
    : `<p class="muted" style="margin:10px 0"><strong>Priority lock:</strong> Already at HIGH priority. Severity cannot be lowered.</p>`;

  const hosp = hospitalsById[c.assigned_hospital_id] || null;
  const match = detail.match || null;
  let matchBannerHtml = "";
  if (c.status === "manual_control_room" || (match && match.control_room_alert)) {
    matchBannerHtml = `
      <div class="alert alert-error" style="border:2px solid var(--danger);font-size:15px">
        <strong>⚠ CALL EMERGENCY CONTROL ROOM (108) IMMEDIATELY</strong><br>
        ${escapeHtml(c.match_reason || (match && match.control_room_message) || "No qualifying hospital found.")}
      </div>`;
  } else if (c.assigned_hospital_id) {
    const travelTxt =
      c.travel_minutes !== null && c.travel_minutes !== undefined
        ? `${c.travel_is_estimate ? "~" : ""}${Math.round(Number(c.travel_minutes))} min${c.travel_is_estimate ? " (estimate)" : ""}`
        : "";
    matchBannerHtml = `
      <div class="alert alert-info" style="border:1.5px solid var(--accent)">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <div>
            <strong>Recommended Hospital (by Python code):</strong>
            ${escapeHtml(hosp ? hosp.name : c.assigned_hospital_id)}
            ${hosp ? `<span class="muted">(${escapeHtml(hosp.area)} · ${escapeHtml(hosp.phone)})</span>` : ""}
          </div>
          ${travelTxt ? `<span class="chip info">${escapeHtml(travelTxt)}</span>` : ""}
        </div>
        ${c.match_reason ? `<div style="margin-top:6px"><strong>Why chosen:</strong> ${escapeHtml(c.match_reason)}</div>` : ""}
      </div>`;
  }

  let matchDetailsHtml = "";
  if (match) {
    const alts = (match.alternatives || [])
      .map(
        (a) =>
          `<li><strong>${escapeHtml(a.hospital_name)}</strong> — ${escapeHtml(a.match_reason)}</li>`
      )
      .join("");
    const skipped = (match.disqualified || [])
      .map(
        (d) =>
          `<li><strong>${escapeHtml(d.hospital_name)}</strong>: ${escapeHtml((d.reasons || []).join("; "))}</li>`
      )
      .join("");
    if (alts || skipped) {
      matchDetailsHtml = `
        <details style="margin:10px 0">
          <summary style="cursor:pointer;font-weight:600;color:var(--accent)">See all hospital checks (alternatives &amp; skipped)</summary>
          ${alts ? `<p class="muted" style="margin:8px 0 4px"><strong>Other qualifying hospitals:</strong></p><ul style="margin:0 0 8px 18px;font-size:13px">${alts}</ul>` : ""}
          ${skipped ? `<p class="muted" style="margin:8px 0 4px"><strong>Filtered out (did not qualify):</strong></p><ul style="margin:0 0 8px 18px;font-size:13px">${skipped}</ul>` : ""}
        </details>`;
    }
  }

  const allergyInfo = detail.allergy_info || { has_allergy: false, allergy_warning: "", stored_allergies: c.allergies || "None recorded" };
  const allergyHtml = allergyInfo.has_allergy
    ? `<div class="alert alert-error" style="border:1.5px solid var(--danger)"><strong>⚠ ${escapeHtml(allergyInfo.allergy_warning)}</strong></div>`
    : "";

  const handoverText = c.ai_handover_draft || "";
  const handoverBadge = c.ai_is_fallback
    ? '<span class="chip warn">Plain template (AI fallback) — not a diagnosis</span>'
    : '<span class="chip info">AI draft, not a diagnosis</span>';
  const handoverHtml = `
    <div style="margin:14px 0;padding:14px;border:1px solid var(--border);border-radius:12px;background:var(--bg)">
      <div class="hospital-header" style="margin-bottom:8px">
        <div>
          <h3 style="margin:0">Handover Draft</h3>
          <div class="muted">Injury &amp; vitals only · No names or phone numbers sent to AI · No medicines or doses.</div>
        </div>
        <button type="button" class="btn-sm" id="genHandoverBtn" data-case-id="${escapeHtml(c.id)}">
          ${handoverText ? "Regenerate Draft" : "Generate AI Draft"}
        </button>
      </div>
      <div id="handoverMsg"></div>
      ${
        handoverText
          ? `<div style="margin-bottom:8px">${handoverBadge}</div>
             <pre style="white-space:pre-wrap;font-family:inherit;font-size:13px;margin:0;padding:12px;background:#fff;border:1px solid var(--border);border-radius:10px">${escapeHtml(handoverText)}</pre>`
          : '<p class="muted" style="margin:0">Click "Generate AI Draft" to create a short handover draft (falls back to a plain template if AI is unavailable).</p>'
      }
    </div>`;

  box.innerHTML = `
    <div class="chips" style="margin-bottom:10px">
      <span class="chip info">${escapeHtml(c.case_code)}</span>
      <span class="chip ${severityChipClass(c.final_severity)}">Priority: ${escapeHtml((c.final_severity || "").toUpperCase())}</span>
      <span class="chip">${escapeHtml(scoreLabel)}</span>
      <span class="chip">Status: ${escapeHtml(c.status)}</span>
      <span class="chip">Blood: ${escapeHtml(c.blood_group)}${c.needs_blood ? " (Bleeding)" : ""}</span>
      ${c.is_pregnant ? '<span class="chip warn">Pregnant</span>' : ""}
    </div>

    ${allergyHtml}
    ${matchBannerHtml}
    ${matchDetailsHtml}

    <div class="nav-actions" style="margin:10px 0">
      <button type="button" class="btn-secondary btn-sm" id="rematchBtn" data-case-id="${escapeHtml(c.id)}">Re-check Best Hospital</button>
      ${
        c.status !== "cancelled" && c.status !== "discharged"
          ? `<button type="button" class="btn-secondary btn-sm" id="cancelCaseBtn" data-case-id="${escapeHtml(c.id)}">Cancel Case (Release)</button>`
          : ""
      }
    </div>

    <div class="alert ${bannerCls}">
      <strong>Calculated by Python NEWS2 code (not AI):</strong> ${escapeHtml(triage.summary || "")}
      ${c.severity_override_reason ? `<br><strong>Staff raise reason:</strong> ${escapeHtml(c.severity_override_reason)}` : ""}
    </div>

    <p><strong>${escapeHtml(c.patient_name)}</strong> · ${escapeHtml(c.age)} yrs · ${escapeHtml(c.sex)} · ${escapeHtml(c.injury_type)}</p>
    <p class="muted"><strong>Pickup:</strong> ${escapeHtml(c.pickup_address)} (${escapeHtml(c.pickup_lat)}, ${escapeHtml(c.pickup_lng)})</p>
    <p class="muted"><strong>Allergies:</strong> ${escapeHtml(c.allergies || "None recorded")}</p>
    ${c.injury_notes ? `<p class="muted"><strong>Notes:</strong> ${escapeHtml(c.injury_notes)}</p>` : ""}

    <div class="chips" style="margin:10px 0 14px">
      ${vitalChip("Breathing", "respiratory_rate", c.respiratory_rate, "/min")}
      ${vitalChip("SpO2", "spo2", c.spo2, "%")}
      ${vitalChip("Oxygen", "on_oxygen", c.on_oxygen === null ? null : c.on_oxygen ? "On O2" : "Room air")}
      ${vitalChip("Sys BP", "systolic_bp", c.systolic_bp, " mmHg")}
      ${vitalChip("Heart Rate", "heart_rate", c.heart_rate, " bpm")}
      ${vitalChip("Consciousness", "consciousness", c.consciousness)}
      ${vitalChip("Temp", "temperature_c", c.temperature_c, " °C")}
    </div>

    ${handoverHtml}
    ${overrideHtml}

    <h3>Event Timeline</h3>
    ${
      events.length
        ? events
            .map(
              (ev) => `
              <div class="timeline-item ${escapeHtml(ev.status)}">
                <strong>${escapeHtml(ev.step_name)}</strong> — ${escapeHtml(ev.message)}
                <div class="muted">${escapeHtml(formatDateTime(ev.created_at))}</div>
              </div>`
            )
            .join("")
        : '<p class="muted">No timeline events yet.</p>'
    }
  `;

  const rematchBtn = document.getElementById("rematchBtn");
  if (rematchBtn) {
    rematchBtn.addEventListener("click", async () => {
      rematchBtn.disabled = true;
      rematchBtn.textContent = "Checking hospitals...";
      try {
        const updated = await apiFetch(
          `/api/cases/${encodeURIComponent(rematchBtn.dataset.caseId)}/match`,
          { method: "POST" }
        );
        renderSelectedCase(updated);
        await loadCases();
      } catch (err) {
        showMessage("pageMsg", "error", err.message);
        rematchBtn.disabled = false;
        rematchBtn.textContent = "Re-check Best Hospital";
      }
    });
  }

  const genHandoverBtn = document.getElementById("genHandoverBtn");
  if (genHandoverBtn) {
    genHandoverBtn.addEventListener("click", async () => {
      genHandoverBtn.disabled = true;
      genHandoverBtn.textContent = "Generating...";
      showMessage("handoverMsg", "info", "Generating short handover draft (injury & vitals only)...");
      try {
        const updated = await apiFetch(
          `/api/cases/${encodeURIComponent(genHandoverBtn.dataset.caseId)}/handover-draft`,
          { method: "POST" }
        );
        renderSelectedCase(updated);
      } catch (err) {
        showMessage("handoverMsg", "error", err.message);
        genHandoverBtn.disabled = false;
        genHandoverBtn.textContent = "Generate AI Draft";
      }
    });
  }

  const cancelBtn = document.getElementById("cancelCaseBtn");
  if (cancelBtn) {
    cancelBtn.addEventListener("click", async () => {
      cancelBtn.disabled = true;
      cancelBtn.textContent = "Cancelling...";
      try {
        await apiFetch(`/api/cases/${encodeURIComponent(cancelBtn.dataset.caseId)}/cancel`, {
          method: "POST",
          body: JSON.stringify({ reason: "Cancelled by ambulance staff" }),
        });
        await openCaseDetail(cancelBtn.dataset.caseId);
        await loadCases();
      } catch (err) {
        showMessage("pageMsg", "error", err.message);
        cancelBtn.disabled = false;
        cancelBtn.textContent = "Cancel Case (Release)";
      }
    });
  }

  const raiseForm = document.getElementById("raiseSeverityForm");
  if (raiseForm) {
    raiseForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const btn = document.getElementById("raiseBtn");
      const reason = document.getElementById("raiseReason").value.trim();
      const newSev = document.getElementById("raiseLevel").value;
      if (reason.length < 3) {
        showMessage("overrideMsg", "error", "Please enter a short reason (at least 3 characters).");
        return;
      }
      btn.disabled = true;
      showMessage("overrideMsg", "info", "Raising priority...");
      try {
        const updated = await apiFetch(
          `/api/cases/${encodeURIComponent(raiseForm.dataset.caseId)}/severity`,
          {
            method: "PATCH",
            body: JSON.stringify({ new_severity: newSev, reason }),
          }
        );
        renderSelectedCase(updated);
        await loadCases();
      } catch (err) {
        showMessage("overrideMsg", "error", err.message);
        btn.disabled = false;
      }
    });
  }
}

async function openCaseDetail(caseId) {
  try {
    const detail = await apiFetch(`/api/cases/${encodeURIComponent(caseId)}`);
    renderSelectedCase(detail);
    document.getElementById("selectedCaseCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    showMessage("pageMsg", "error", err.message);
  }
}

async function loadCases() {
  const box = document.getElementById("casesList");
  box.innerHTML = '<p class="muted">Loading cases...</p>';
  try {
    const [hospitals, list] = await Promise.all([
      apiFetch("/api/hospitals"),
      apiFetch("/api/cases"),
    ]);
    hospitalsById = Object.fromEntries(hospitals.map((h) => [h.id, h]));
    if (!list.length) {
      box.innerHTML = '<div class="alert alert-info">No ambulance cases created yet. Use the form above to add a fake demo case.</div>';
      return;
    }
    box.innerHTML = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Case</th>
              <th>Patient (Fake)</th>
              <th>Injury</th>
              <th>NEWS2 / Priority</th>
              <th>Matched Hospital</th>
              <th>Blood</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${list
              .map(
                (c) => {
                  const scoreTxt = c.manual_assessment_required
                    ? "Manual"
                    : c.news2_score === null || c.news2_score === undefined
                    ? "—"
                    : `NEWS2 ${c.news2_score}`;
                  const h = hospitalsById[c.assigned_hospital_id];
                  const hospCell =
                    c.status === "manual_control_room"
                      ? '<span class="chip danger">CALL CONTROL ROOM</span>'
                      : h
                      ? `${escapeHtml(h.name)}${
                          c.travel_minutes !== null && c.travel_minutes !== undefined
                            ? `<div class="muted">${c.travel_is_estimate ? "~" : ""}${Math.round(Number(c.travel_minutes))} min${c.travel_is_estimate ? " (estimate)" : ""}</div>`
                            : ""
                        }`
                      : '<span class="muted">Pending</span>';
                  return `
                <tr>
                  <td><strong>${escapeHtml(c.case_code)}</strong></td>
                  <td>${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</td>
                  <td>${escapeHtml(c.injury_type)}</td>
                  <td>
                    <span class="chip ${severityChipClass(c.final_severity)}">${escapeHtml((c.final_severity || "").toUpperCase())}</span>
                    <span class="muted">${escapeHtml(scoreTxt)}</span>
                  </td>
                  <td>${hospCell}</td>
                  <td>${escapeHtml(c.blood_group)}${c.needs_blood ? ' <span class="chip danger">Bleeding</span>' : ""}</td>
                  <td><button type="button" class="btn-secondary btn-sm" data-view-case="${escapeHtml(c.id)}">View</button></td>
                </tr>`;
                }
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
  } catch (err) {
    box.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

document.getElementById("sex").addEventListener("change", syncPregnancyToggle);

document.getElementById("locationPreset").addEventListener("change", (e) => {
  if (!e.target.value) return;
  const [addr, lat, lng] = e.target.value.split("|");
  document.getElementById("pickupAddress").value = addr;
  document.getElementById("pickupLat").value = lat;
  document.getElementById("pickupLng").value = lng;
});

document.getElementById("gpsBtn").addEventListener("click", () => {
  const status = document.getElementById("gpsStatus");
  if (!navigator.geolocation) {
    status.textContent = "GPS is not supported in this browser. Pick a Chennai preset instead.";
    return;
  }
  status.textContent = "Getting device coordinates...";
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      document.getElementById("pickupLat").value = pos.coords.latitude.toFixed(5);
      document.getElementById("pickupLng").value = pos.coords.longitude.toFixed(5);
      if (!document.getElementById("pickupAddress").value.trim()) {
        document.getElementById("pickupAddress").value = "GPS Location, Chennai";
      }
      status.textContent = "Coordinates updated from GPS.";
    },
    () => {
      status.textContent = "Could not access GPS. Please select a Chennai preset or enter coordinates.";
    },
    { timeout: 6000 }
  );
});

document.getElementById("fillSampleBtn").addEventListener("click", () => {
  document.getElementById("patientName").value = "Suresh Babu (Fake Sample)";
  document.getElementById("age").value = "38";
  document.getElementById("sex").value = "male";
  syncPregnancyToggle();
  document.getElementById("injuryType").value = "Road Traffic Accident";
  document.getElementById("bloodGroup").value = "B+";
  document.getElementById("allergies").value = "Penicillin";
  document.getElementById("needsBlood").checked = true;
  document.getElementById("injuryNotes").value = "Fake sample road accident with right leg bleeding.";
  document.getElementById("pickupAddress").value = "Kathipara Junction, Guindy, Chennai";
  document.getElementById("pickupLat").value = "13.0076";
  document.getElementById("pickupLng").value = "80.2055";
  document.getElementById("respRate").value = "24";
  document.getElementById("spo2").value = "93";
  document.getElementById("onOxygen").value = "true";
  document.getElementById("systolicBp").value = "96";
  document.getElementById("heartRate").value = "118";
  document.getElementById("consciousness").value = "alert";
  document.getElementById("temperatureC").value = "36.9";
  showMessage("formMsg", "info", "Filled with a fake sample patient. Click Create Emergency Case to save.");
});

document.getElementById("intakeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("submitCaseBtn");
  const oxRaw = document.getElementById("onOxygen").value;
  const consRaw = document.getElementById("consciousness").value;

  const payload = {
    patient_name: document.getElementById("patientName").value.trim(),
    age: Number(document.getElementById("age").value),
    sex: document.getElementById("sex").value,
    is_pregnant: document.getElementById("isPregnant").checked,
    injury_type: document.getElementById("injuryType").value,
    injury_notes: document.getElementById("injuryNotes").value.trim(),
    needs_blood: document.getElementById("needsBlood").checked,
    blood_group: document.getElementById("bloodGroup").value,
    allergies: document.getElementById("allergies").value.trim(),
    pickup_address: document.getElementById("pickupAddress").value.trim(),
    pickup_lat: Number(document.getElementById("pickupLat").value),
    pickup_lng: Number(document.getElementById("pickupLng").value),
    respiratory_rate: parseOptionalInt("respRate"),
    spo2: parseOptionalInt("spo2"),
    on_oxygen: oxRaw === "" ? null : oxRaw === "true",
    systolic_bp: parseOptionalInt("systolicBp"),
    heart_rate: parseOptionalInt("heartRate"),
    consciousness: consRaw === "" ? null : consRaw,
    temperature_c: parseOptionalFloat("temperatureC"),
  };

  const errText = clientValidate(payload);
  if (errText) {
    showMessage("formMsg", "error", errText);
    return;
  }

  btn.disabled = true;
  showMessage("formMsg", "info", "Saving emergency case...");
  try {
    const res = await apiFetch("/api/cases", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showMessage("formMsg", "ok", `Created case ${res.case.case_code} for ${res.case.patient_name}.`);
    document.getElementById("intakeForm").reset();
    document.getElementById("pickupLat").value = "13.0076";
    document.getElementById("pickupLng").value = "80.2055";
    syncPregnancyToggle();
    renderSelectedCase(res);
    await loadCases();
  } catch (err) {
    showMessage("formMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("casesList").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-view-case]");
  if (btn) openCaseDetail(btn.dataset.viewCase);
});

document.getElementById("refreshCasesBtn").addEventListener("click", loadCases);
document.getElementById("logoutBtn").addEventListener("click", logout);

async function loadAmbAlerts() {
  const card = document.getElementById("ambAlertsCard");
  const box = document.getElementById("ambAlertsBox");
  if (!card || !box) return;
  try {
    const alerts = await apiFetch("/api/alerts");
    if (!alerts || !alerts.length) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    box.innerHTML = alerts
      .slice(0, 5)
      .map((a) => {
        const cls = a.status === "error" ? "alert-error" : "alert-warn";
        return `
          <div class="alert ${cls}" style="margin-bottom:8px">
            <strong>${escapeHtml(a.step_name)}</strong>
            ${a.case_code ? ` · <strong>${escapeHtml(a.case_code)}</strong>` : ""}:
            ${escapeHtml(a.message)}
            <div class="muted">${escapeHtml(formatDateTime(a.created_at))}</div>
          </div>`;
      })
      .join("");
  } catch (_) {}
}

(async () => {
  ambUser = await requireAuth(["ambulance", "super_admin"]);
  if (!ambUser) return;
  document.getElementById("who").textContent =
    `${ambUser.full_name || ambUser.email} · ${roleLabel(ambUser.role)}`;
  syncPregnancyToggle();
  await Promise.all([loadCases(), loadAmbAlerts()]);
  setInterval(() => {
    loadAmbAlerts();
    loadCases();
  }, 10000);
})();
