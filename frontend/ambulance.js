/* Clinova Ambulance Intake Page (Phase 3) */

let ambUser = null;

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

function renderSelectedCase(detail) {
  const card = document.getElementById("selectedCaseCard");
  const box = document.getElementById("selectedCaseContent");
  const c = detail.case;
  const events = detail.events || [];
  card.style.display = "block";

  const vitalChip = (label, val, unit = "") =>
    `<span class="chip">${escapeHtml(label)}: <strong>${val === null || val === undefined ? "Missing" : escapeHtml(val) + unit}</strong></span>`;

  box.innerHTML = `
    <div class="chips" style="margin-bottom:10px">
      <span class="chip info">${escapeHtml(c.case_code)}</span>
      <span class="chip">Status: ${escapeHtml(c.status)}</span>
      <span class="chip">Blood: ${escapeHtml(c.blood_group)}${c.needs_blood ? " (Bleeding)" : ""}</span>
      ${c.is_pregnant ? '<span class="chip warn">Pregnant</span>' : ""}
    </div>
    <p><strong>${escapeHtml(c.patient_name)}</strong> · ${escapeHtml(c.age)} yrs · ${escapeHtml(c.sex)} · ${escapeHtml(c.injury_type)}</p>
    <p class="muted"><strong>Pickup:</strong> ${escapeHtml(c.pickup_address)} (${escapeHtml(c.pickup_lat)}, ${escapeHtml(c.pickup_lng)})</p>
    <p class="muted"><strong>Allergies:</strong> ${escapeHtml(c.allergies || "None recorded")}</p>
    ${c.injury_notes ? `<p class="muted"><strong>Notes:</strong> ${escapeHtml(c.injury_notes)}</p>` : ""}
    <div class="chips" style="margin:10px 0 16px">
      ${vitalChip("Breathing", c.respiratory_rate, "/min")}
      ${vitalChip("SpO2", c.spo2, "%")}
      ${vitalChip("Oxygen", c.on_oxygen === null ? null : c.on_oxygen ? "On O2" : "Room air")}
      ${vitalChip("Sys BP", c.systolic_bp, " mmHg")}
      ${vitalChip("Heart Rate", c.heart_rate, " bpm")}
      ${vitalChip("Consciousness", c.consciousness)}
      ${vitalChip("Temp", c.temperature_c, " °C")}
    </div>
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
    const list = await apiFetch("/api/cases");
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
              <th>Blood</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${list
              .map(
                (c) => `
                <tr>
                  <td><strong>${escapeHtml(c.case_code)}</strong></td>
                  <td>${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</td>
                  <td>${escapeHtml(c.injury_type)}</td>
                  <td>${escapeHtml(c.blood_group)}${c.needs_blood ? ' <span class="chip danger">Bleeding</span>' : ""}</td>
                  <td><span class="chip">${escapeHtml(c.status)}</span></td>
                  <td><button type="button" class="btn-secondary btn-sm" data-view-case="${escapeHtml(c.id)}">View</button></td>
                </tr>`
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

(async () => {
  ambUser = await requireAuth(["ambulance", "super_admin"]);
  if (!ambUser) return;
  document.getElementById("who").textContent =
    `${ambUser.full_name || ambUser.email} · ${roleLabel(ambUser.role)}`;
  syncPregnancyToggle();
  await loadCases();
})();
