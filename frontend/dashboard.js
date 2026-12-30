/* Clinova Dashboard (Phase 1) */

let currentUser = null;
let hospitalsCache = [];
let requestsCache = [];
let editingHospitalId = null;

function formatCountdown(expiresAtIso) {
  if (!expiresAtIso) return "";
  const diffSec = Math.floor((new Date(expiresAtIso).getTime() - Date.now()) / 1000);
  if (diffSec <= 0) return "Expired — switching hospital";
  const m = Math.floor(diffSec / 60);
  const s = diffSec % 60;
  return `${m}m ${String(s).padStart(2, "0")}s left`;
}

function canDecideRequest(req) {
  if (!currentUser) return false;
  if (currentUser.role === "super_admin") return true;
  if (
    (currentUser.role === "doctor" || currentUser.role === "hospital_admin") &&
    currentUser.hospital_id === req.hospital_id
  ) {
    return true;
  }
  return false;
}

function renderRequests() {
  const box = document.getElementById("requestsBox");
  if (!box) return;
  if (!requestsCache.length) {
    box.innerHTML = '<div class="alert alert-info">No hospital booking requests right now.</div>';
    return;
  }

  box.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Case / Patient</th>
            <th>Hospital</th>
            <th>Priority &amp; Injury</th>
            <th>Status / Timer</th>
            <th>Reserved / Details</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          ${requestsCache
            .map((r) => {
              const sevCls =
                r.final_severity === "high" ? "danger" : r.final_severity === "medium" ? "warn" : "ok";
              const stCls =
                r.status === "accepted"
                  ? "ok"
                  : r.status === "pending"
                  ? "info"
                  : r.status === "rejected" || r.status === "timed_out"
                  ? "warn"
                  : "";
              const timerHtml =
                r.status === "pending"
                  ? `<div class="muted">${escapeHtml(formatCountdown(r.expires_at))}</div>`
                  : "";
              const resParts = [];
              if (r.bed_type_reserved) resParts.push(`${r.bed_type_reserved.toUpperCase()} bed`);
              if (r.blood_units_reserved > 0 && r.blood_group_reserved) {
                resParts.push(`${r.blood_group_reserved} blood (${r.blood_units_reserved}u)`);
              }
              if (r.doctor_id_reserved) resParts.push("Specialist locked");
              const detailsTxt = resParts.length
                ? `Reserved: ${resParts.join(", ")}`
                : r.match_reason || r.decision_note || "—";

              let actionsHtml = '<span class="muted">—</span>';
              if (r.status === "pending" && canDecideRequest(r)) {
                actionsHtml = `
                  <div class="nav-actions" style="gap:6px">
                    <button type="button" class="btn-sm" data-req-accept="${escapeHtml(r.id)}">Accept &amp; Reserve</button>
                    <button type="button" class="btn-secondary btn-sm" data-req-reject="${escapeHtml(r.id)}">Reject</button>
                  </div>`;
              } else if (r.status === "accepted" && canDecideRequest(r)) {
                actionsHtml = `
                  <div class="nav-actions" style="gap:6px">
                    <button type="button" class="btn-secondary btn-sm" data-case-discharge="${escapeHtml(r.case_id)}">Discharge</button>
                    <button type="button" class="btn-secondary btn-sm" data-case-cancel="${escapeHtml(r.case_id)}">Cancel</button>
                  </div>`;
              } else if (
                (r.status === "pending" || r.status === "accepted") &&
                currentUser &&
                currentUser.role === "ambulance"
              ) {
                actionsHtml = `<button type="button" class="btn-secondary btn-sm" data-case-cancel="${escapeHtml(r.case_id)}">Cancel</button>`;
              }

              return `
                <tr>
                  <td>
                    <strong>${escapeHtml(r.case_code || r.case_id.slice(0, 8))}</strong>
                    <div class="muted">${escapeHtml(r.patient_name || "Patient")}</div>
                  </td>
                  <td>${escapeHtml(r.hospital_name || r.hospital_id)}</td>
                  <td>
                    <span class="chip ${sevCls}">${escapeHtml((r.final_severity || "").toUpperCase())}</span>
                    <div class="muted">${escapeHtml(r.injury_type || "")}${r.needs_blood ? ` · Blood ${escapeHtml(r.blood_group)}` : ""}</div>
                  </td>
                  <td><span class="chip ${stCls}">${escapeHtml(r.status)}</span>${timerHtml}</td>
                  <td class="muted">${escapeHtml(detailsTxt)}</td>
                  <td>${actionsHtml}</td>
                </tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

function meterHtml(label, avail, total) {
  const a = Number(avail) || 0;
  const t = Number(total) || 0;
  const pct = t > 0 ? Math.round((a / t) * 100) : 0;
  const cls = pct >= 45 ? "" : pct >= 20 ? "mid" : "low";
  return `
    <div class="meter">
      <div class="meter-top">
        <span>${escapeHtml(label)}</span>
        <strong>${a} / ${t} free</strong>
      </div>
      <div class="meter-bar">
        <div class="meter-fill ${cls}" style="width:${pct}%"></div>
      </div>
    </div>`;
}

function canEditHospital(hospitalId) {
  if (!currentUser) return false;
  if (currentUser.role === "super_admin") return true;
  if (currentUser.role === "hospital_admin" && currentUser.hospital_id === hospitalId) return true;
  return false;
}

function renderShadowMode(data) {
  const box = document.getElementById("shadowModeBox");
  const badge = document.getElementById("shadowBadge");
  if (!box || !badge) return;
  const alerts = (data && data.alerts) || [];
  if (!alerts.length) {
    badge.textContent = "All Hospitals Normal";
    badge.className = "chip ok";
    box.innerHTML = '<div class="alert alert-ok" style="margin-bottom:0">No ICU shortage detected right now across active Chennai hospitals (real bed vs incoming critical counts).</div>';
    return;
  }
  badge.textContent = `${alerts.length} ICU Warning${alerts.length > 1 ? "s" : ""}`;
  badge.className = "chip danger";
  box.innerHTML = alerts
    .map((a) => {
      const cls = a.level === "exhausted" ? "alert-error" : "alert-warn";
      return `
        <div class="alert ${cls}" style="margin-bottom:8px">
          <strong>${escapeHtml(a.level === "exhausted" ? "ICU FULL" : "ICU SHORTAGE")}:</strong>
          ${escapeHtml(a.message)}
        </div>`;
    })
    .join("");
}

function renderStockAlertsBanner(data) {
  const box = document.getElementById("stockAlertsBox");
  const badge = document.getElementById("stockAlertsBadge");
  if (!box || !badge) return;
  const s = (data && data.summary) || {};
  const alerts = (data && data.all_alerts) || [];
  const total = s.total_alerts || 0;

  if (!total) {
    badge.textContent = "All Stock Normal";
    badge.className = "chip ok";
    box.innerHTML =
      '<div class="alert alert-ok" style="margin-bottom:0">No low blood or medicine stock alerts right now.</div>';
    return;
  }

  badge.textContent =
    s.critical_count > 0
      ? `${total} Alert${total > 1 ? "s" : ""} (${s.critical_count} Out of Stock)`
      : `${total} Low Stock Alert${total > 1 ? "s" : ""}`;
  badge.className = s.critical_count > 0 ? "chip danger" : "chip warn";

  const topItems = alerts.slice(0, 4);
  const moreCount = alerts.length - topItems.length;
  box.innerHTML =
    topItems
      .map((a) => {
        const cls = a.level === "critical" ? "alert-error" : "alert-warn";
        const tag = a.level === "critical" ? "OUT OF STOCK" : "LOW STOCK";
        return `
          <div class="alert ${cls}" style="margin-bottom:8px">
            <strong>${tag}:</strong> ${escapeHtml(a.message)}
          </div>`;
      })
      .join("") +
    (moreCount > 0
      ? `<p class="muted" style="margin:4px 0 0">+ ${moreCount} more low-stock item${moreCount > 1 ? "s" : ""}. Click <strong>Manage Stock</strong> to view all and restock.</p>`
      : "");
}

function renderAlerts(alerts) {
  const sec = document.getElementById("alertsSection");
  const box = document.getElementById("alertsBox");
  if (!sec || !box) return;
  if (!alerts || !alerts.length) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  box.innerHTML = alerts
    .slice(0, 6)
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
}

function renderHospitals() {
  const grid = document.getElementById("hospitalGrid");
  if (!hospitalsCache.length) {
    grid.innerHTML = '<div class="alert alert-info">No hospitals found yet. Run sql/03_seed_chennai.sql or add one in the Admin Console.</div>';
    return;
  }

  let sumIcu = 0, sumIcuT = 0, sumTr = 0, sumTrT = 0, sumOr = 0, sumOrT = 0, sumV = 0, sumVT = 0;
  for (const h of hospitalsCache) {
    sumIcu += Number(h.icu_beds_available) || 0;
    sumIcuT += Number(h.icu_beds_total) || 0;
    sumTr += Number(h.trauma_beds_available) || 0;
    sumTrT += Number(h.trauma_beds_total) || 0;
    sumOr += Number(h.operating_rooms_available) || 0;
    sumOrT += Number(h.operating_rooms_total) || 0;
    sumV += Number(h.ventilators_available) || 0;
    sumVT += Number(h.ventilators_total) || 0;
  }
  document.getElementById("sumIcu").textContent = `${sumIcu} / ${sumIcuT}`;
  document.getElementById("sumTrauma").textContent = `${sumTr} / ${sumTrT}`;
  document.getElementById("sumOr").textContent = `${sumOr} / ${sumOrT}`;
  document.getElementById("sumVent").textContent = `${sumV} / ${sumVT}`;

  grid.innerHTML = hospitalsCache
    .map((h) => {
      const isMine = currentUser && currentUser.hospital_id === h.id;
      const bloodChips = (h.blood_inventory || [])
        .map((b) => {
          const cls = b.units_available === 0 ? "danger" : b.units_available <= 2 ? "warn" : "ok";
          return `<span class="chip ${cls}">${escapeHtml(b.blood_group)}: ${escapeHtml(b.units_available)}</span>`;
        })
        .join("");
      const docChips = (h.doctors || [])
        .map((d) => {
          const cls = d.is_available ? "ok" : "";
          const state = d.is_available ? "On duty" : "Busy";
          return `<span class="chip ${cls}">${escapeHtml(d.specialty)} (${state})</span>`;
        })
        .join("");
      const eqChips = (h.equipment || [])
        .map(
          (e) =>
            `<span class="chip">${escapeHtml(e.equipment_name)}: ${escapeHtml(e.available_count)}/${escapeHtml(e.total_count)}</span>`
        )
        .join("");

      return `
        <article class="card" style="margin-bottom:0">
          <div class="hospital-header">
            <div>
              <h3 style="margin:0">${escapeHtml(h.name)} ${isMine ? '<span class="chip info">Your Hospital</span>' : ""}</h3>
              <div class="muted">${escapeHtml(h.area)} · ${escapeHtml(h.phone)}</div>
            </div>
            ${
              canEditHospital(h.id)
                ? `<div class="nav-actions" style="gap:6px">
                     <button type="button" class="btn-sm" data-edit-hosp="${escapeHtml(h.id)}">Update</button>
                     <button type="button" class="btn-secondary btn-sm" data-sim-full="${escapeHtml(h.id)}">Simulate hospital full</button>
                   </div>`
                : ""
            }
          </div>

          ${meterHtml("ICU Beds", h.icu_beds_available, h.icu_beds_total)}
          ${meterHtml("Trauma Beds", h.trauma_beds_available, h.trauma_beds_total)}
          ${meterHtml("Operating Rooms", h.operating_rooms_available, h.operating_rooms_total)}
          ${meterHtml("Ventilators", h.ventilators_available, h.ventilators_total)}

          <div style="margin-top:10px">
            <div class="muted"><strong>Blood Stock (units):</strong></div>
            <div class="chips">${bloodChips || '<span class="muted">None</span>'}</div>
          </div>

          <div style="margin-top:10px">
            <div class="muted"><strong>Doctors:</strong></div>
            <div class="chips">${docChips || '<span class="muted">None listed</span>'}</div>
          </div>

          <div style="margin-top:10px">
            <div class="muted"><strong>Equipment:</strong></div>
            <div class="chips">${eqChips || '<span class="muted">None listed</span>'}</div>
          </div>

          <div class="muted" style="margin-top:10px">Last updated: ${escapeHtml(formatDateTime(h.updated_at))}</div>
        </article>`;
    })
    .join("");
}

function renderCases(cases) {
  const box = document.getElementById("casesBox");
  const hospMap = Object.fromEntries(hospitalsCache.map((h) => [h.id, h.name]));
  if (!cases.length) {
    box.innerHTML = '<div class="alert alert-info">No emergency cases visible for your account right now.</div>';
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
            <th>Priority</th>
            <th>Assigned Hospital</th>
            <th>Status</th>
            <th>Updated</th>
            <th>Handover</th>
          </tr>
        </thead>
        <tbody>
          ${cases
            .map((c) => {
              const sevCls =
                c.final_severity === "high" ? "danger" : c.final_severity === "medium" ? "warn" : "ok";
              const scoreTxt = c.manual_assessment_required
                ? " (Manual)"
                : c.news2_score !== null && c.news2_score !== undefined
                ? ` (NEWS2 ${c.news2_score})`
                : "";
              return `
                <tr>
                  <td><strong>${escapeHtml(c.case_code)}</strong></td>
                  <td>${escapeHtml(c.patient_name)} (${escapeHtml(c.age)}y)</td>
                  <td>${escapeHtml(c.injury_type)}</td>
                  <td><span class="chip ${sevCls}">${escapeHtml((c.final_severity || "").toUpperCase())}</span><span class="muted">${escapeHtml(scoreTxt)}</span></td>
                  <td>${
                    c.status === "manual_control_room"
                      ? '<span class="chip danger">CALL CONTROL ROOM</span>'
                      : escapeHtml(hospMap[c.assigned_hospital_id] || "Unassigned")
                  }</td>
                  <td><span class="chip">${escapeHtml(c.status)}</span></td>
                  <td class="muted">${escapeHtml(formatDateTime(c.updated_at))}</td>
                  <td>
                    <div class="nav-actions" style="gap:6px">
                      <button type="button" class="btn-secondary btn-sm" data-open-handover="${escapeHtml(c.id)}">Handover</button>
                      <a href="history.html?case_id=${encodeURIComponent(c.id)}" class="btn btn-secondary btn-sm">History</a>
                    </div>
                  </td>
                </tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

async function loadAll() {
  showMessage("dashError", "", "");
  try {
    const stockQs =
      currentUser && currentUser.hospital_id
        ? `?hospital_id=${encodeURIComponent(currentUser.hospital_id)}`
        : "";
    const [hospitals, cases, requests, shadow, alerts, stockAlerts] = await Promise.all([
      apiFetch("/api/hospitals"),
      apiFetch("/api/cases"),
      apiFetch("/api/requests"),
      apiFetch("/api/shadow-mode"),
      apiFetch("/api/alerts"),
      apiFetch(`/api/stock-alerts${stockQs}`),
    ]);
    hospitalsCache = hospitals;
    requestsCache = requests;
    renderShadowMode(shadow);
    renderStockAlertsBanner(stockAlerts);
    renderAlerts(alerts);
    renderRequests();
    renderHospitals();
    renderCases(cases);
    const updatedEl = document.getElementById("dashLastUpdated");
    if (updatedEl) {
      updatedEl.textContent = `Last updated: ${formatDateTime(new Date().toISOString())}`;
    }
  } catch (err) {
    showMessage("dashError", "error", err.message);
  }
}

function openEditModal(hospitalId) {
  const h = hospitalsCache.find((x) => x.id === hospitalId);
  if (!h) return;
  editingHospitalId = hospitalId;
  showMessage("modalMsg", "", "");
  document.getElementById("modalTitle").textContent = "Update: " + h.name;
  document.getElementById("edIcuAvail").value = h.icu_beds_available;
  document.getElementById("edIcuTot").value = h.icu_beds_total;
  document.getElementById("edTraumaAvail").value = h.trauma_beds_available;
  document.getElementById("edTraumaTot").value = h.trauma_beds_total;
  document.getElementById("edOrAvail").value = h.operating_rooms_available;
  document.getElementById("edOrTot").value = h.operating_rooms_total;
  document.getElementById("edVentAvail").value = h.ventilators_available;
  document.getElementById("edVentTot").value = h.ventilators_total;

  renderModalDoctors(h);
  syncBloodInput(h);
  document.getElementById("editModal").classList.add("open");
}

function syncBloodInput(h) {
  const bg = document.getElementById("edBloodGroup").value;
  const row = (h.blood_inventory || []).find((b) => b.blood_group === bg);
  document.getElementById("edBloodUnits").value = row ? row.units_available : 0;
}

function renderModalDoctors(h) {
  const list = document.getElementById("modalDoctorsList");
  const docs = h.doctors || [];
  if (!docs.length) {
    list.innerHTML = '<p class="muted">No doctors listed yet.</p>';
    return;
  }
  list.innerHTML = docs
    .map(
      (d) => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid #e2e8f0">
        <div><strong>${escapeHtml(d.full_name)}</strong> <span class="muted">(${escapeHtml(d.specialty)})</span></div>
        <button type="button" class="btn-secondary btn-sm" data-toggle-doc="${escapeHtml(d.id)}" data-next="${d.is_available ? "false" : "true"}">
          ${d.is_available ? "Set Busy" : "Set Available"}
        </button>
      </div>`
    )
    .join("");
}

document.getElementById("hospitalGrid").addEventListener("click", async (e) => {
  const editBtn = e.target.closest("[data-edit-hosp]");
  if (editBtn) {
    openEditModal(editBtn.dataset.editHosp);
    return;
  }
  const simBtn = e.target.closest("[data-sim-full]");
  if (simBtn) {
    const hid = simBtn.dataset.simFull;
    const h = hospitalsCache.find((x) => x.id === hid);
    const hName = h ? h.name : "this hospital";
    if (!window.confirm(`Simulate ${hName} becoming FULL (0 ICU & 0 trauma beds) and auto re-route active patients?`)) {
      return;
    }
    simBtn.disabled = true;
    simBtn.textContent = "Re-routing...";
    showMessage("reqActionMsg", "warn", `Simulating ${hName} full and re-routing active cases...`);
    try {
      const res = await apiFetch(`/api/hospitals/${encodeURIComponent(hid)}/simulate-full`, {
        method: "POST",
      });
      if (res.rerouted_count > 0) {
        const summary = res.rerouted_cases
          .map((c) =>
            c.control_room_alert
              ? `${c.case_code} → CALL CONTROL ROOM`
              : `${c.case_code} → ${c.new_hospital_name}`
          )
          .join("; ");
        showMessage(
          "reqActionMsg",
          "warn",
          `${res.hospital_name} is now FULL. Re-routed ${res.rerouted_count} case(s): ${summary}`
        );
      } else {
        showMessage(
          "reqActionMsg",
          "warn",
          `${res.hospital_name} is now FULL (0 ICU & 0 trauma beds). No active incoming cases needed re-routing.`
        );
      }
      await loadAll();
    } catch (err) {
      showMessage("reqActionMsg", "error", err.message);
      await loadAll();
    }
  }
});

document.getElementById("closeModalBtn").addEventListener("click", () => {
  document.getElementById("editModal").classList.remove("open");
});

document.getElementById("edBloodGroup").addEventListener("change", () => {
  const h = hospitalsCache.find((x) => x.id === editingHospitalId);
  if (h) syncBloodInput(h);
});

document.getElementById("capForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMessage("modalMsg", "info", "Saving capacity...");
  try {
    await apiFetch(`/api/hospitals/${encodeURIComponent(editingHospitalId)}/capacity`, {
      method: "PATCH",
      body: JSON.stringify({
        icu_beds_available: Number(document.getElementById("edIcuAvail").value),
        icu_beds_total: Number(document.getElementById("edIcuTot").value),
        trauma_beds_available: Number(document.getElementById("edTraumaAvail").value),
        trauma_beds_total: Number(document.getElementById("edTraumaTot").value),
        operating_rooms_available: Number(document.getElementById("edOrAvail").value),
        operating_rooms_total: Number(document.getElementById("edOrTot").value),
        ventilators_available: Number(document.getElementById("edVentAvail").value),
        ventilators_total: Number(document.getElementById("edVentTot").value),
      }),
    });
    await loadAll();
    showMessage("modalMsg", "ok", "Hospital capacity updated.");
  } catch (err) {
    showMessage("modalMsg", "error", err.message);
  }
});

document.getElementById("bloodForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const bg = document.getElementById("edBloodGroup").value;
  showMessage("modalMsg", "info", "Saving blood stock...");
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(editingHospitalId)}/blood/${encodeURIComponent(bg)}`,
      {
        method: "PUT",
        body: JSON.stringify({
          units_available: Number(document.getElementById("edBloodUnits").value),
        }),
      }
    );
    await loadAll();
    showMessage("modalMsg", "ok", `Updated ${bg} blood stock.`);
  } catch (err) {
    showMessage("modalMsg", "error", err.message);
  }
});

document.getElementById("modalDoctorsList").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-toggle-doc]");
  if (!btn) return;
  showMessage("modalMsg", "info", "Updating doctor status...");
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(editingHospitalId)}/doctors/${encodeURIComponent(btn.dataset.toggleDoc)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ is_available: btn.dataset.next === "true" }),
      }
    );
    await loadAll();
    const h = hospitalsCache.find((x) => x.id === editingHospitalId);
    if (h) renderModalDoctors(h);
    showMessage("modalMsg", "ok", "Doctor availability updated.");
  } catch (err) {
    showMessage("modalMsg", "error", err.message);
  }
});

document.getElementById("addDoctorForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMessage("modalMsg", "info", "Adding doctor...");
  try {
    await apiFetch(`/api/hospitals/${encodeURIComponent(editingHospitalId)}/doctors`, {
      method: "POST",
      body: JSON.stringify({
        full_name: document.getElementById("newDocName").value.trim(),
        specialty: document.getElementById("newDocSpec").value,
        is_available: true,
      }),
    });
    document.getElementById("newDocName").value = "";
    await loadAll();
    const h = hospitalsCache.find((x) => x.id === editingHospitalId);
    if (h) renderModalDoctors(h);
    showMessage("modalMsg", "ok", "Doctor added.");
  } catch (err) {
    showMessage("modalMsg", "error", err.message);
  }
});

document.getElementById("equipForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMessage("modalMsg", "info", "Saving equipment...");
  try {
    await apiFetch(`/api/hospitals/${encodeURIComponent(editingHospitalId)}/equipment`, {
      method: "PUT",
      body: JSON.stringify({
        equipment_name: document.getElementById("edEqName").value.trim(),
        available_count: Number(document.getElementById("edEqAvail").value),
        total_count: Number(document.getElementById("edEqTot").value),
      }),
    });
    document.getElementById("edEqName").value = "";
    await loadAll();
    showMessage("modalMsg", "ok", "Equipment updated.");
  } catch (err) {
    showMessage("modalMsg", "error", err.message);
  }
});

document.getElementById("requestsBox").addEventListener("click", async (e) => {
  const accBtn = e.target.closest("[data-req-accept]");
  const rejBtn = e.target.closest("[data-req-reject]");
  const disBtn = e.target.closest("[data-case-discharge]");
  const canBtn = e.target.closest("[data-case-cancel]");

  if (accBtn) {
    accBtn.disabled = true;
    showMessage("reqActionMsg", "info", "Reserving bed, blood, and specialist in one transaction...");
    try {
      const res = await apiFetch(`/api/requests/${encodeURIComponent(accBtn.dataset.reqAccept)}/accept`, {
        method: "POST",
        body: JSON.stringify({ note: "Accepted on dashboard" }),
      });
      const bloodPart = res.blood_units_reserved > 0 ? `, ${res.blood_group_reserved} blood` : "";
      showMessage(
        "reqActionMsg",
        "ok",
        `Accepted! Atomically reserved ${(res.bed_type_reserved || "").toUpperCase()} bed, ${res.doctor_name}${bloodPart}.`
      );
      await loadAll();
    } catch (err) {
      showMessage("reqActionMsg", "error", err.message);
      await loadAll();
    }
    return;
  }

  if (rejBtn) {
    const reason = window.prompt("Short reason for rejecting this request (optional):", "Ward busy") || "";
    rejBtn.disabled = true;
    showMessage("reqActionMsg", "info", "Rejecting request and contacting next hospital...");
    try {
      await apiFetch(`/api/requests/${encodeURIComponent(rejBtn.dataset.reqReject)}/reject`, {
        method: "POST",
        body: JSON.stringify({ note: reason.trim() }),
      });
      showMessage("reqActionMsg", "warn", "Request rejected. Next qualifying hospital has been contacted.");
      await loadAll();
    } catch (err) {
      showMessage("reqActionMsg", "error", err.message);
      await loadAll();
    }
    return;
  }

  if (disBtn) {
    disBtn.disabled = true;
    showMessage("reqActionMsg", "info", "Discharging patient and releasing reserved resources...");
    try {
      await apiFetch(`/api/cases/${encodeURIComponent(disBtn.dataset.caseDischarge)}/discharge`, {
        method: "POST",
        body: JSON.stringify({ reason: "Discharged from dashboard" }),
      });
      showMessage("reqActionMsg", "ok", "Case discharged and reserved hospital resources released.");
      await loadAll();
    } catch (err) {
      showMessage("reqActionMsg", "error", err.message);
      await loadAll();
    }
    return;
  }

  if (canBtn) {
    canBtn.disabled = true;
    showMessage("reqActionMsg", "info", "Cancelling case and releasing reserved resources...");
    try {
      await apiFetch(`/api/cases/${encodeURIComponent(canBtn.dataset.caseCancel)}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: "Cancelled from dashboard" }),
      });
      showMessage("reqActionMsg", "warn", "Case cancelled and any reserved hospital resources released.");
      await loadAll();
    } catch (err) {
      showMessage("reqActionMsg", "error", err.message);
      await loadAll();
    }
  }
});

document.getElementById("checkTimeoutsBtn").addEventListener("click", async () => {
  showMessage("reqActionMsg", "info", "Checking 2-minute request timeouts...");
  try {
    const res = await apiFetch("/api/requests/check-timeouts", { method: "POST" });
    showMessage(
      "reqActionMsg",
      res.escalated_count > 0 ? "warn" : "ok",
      res.escalated_count > 0
        ? `${res.escalated_count} expired request(s) moved to the next qualifying hospital.`
        : "No pending requests have timed out."
    );
    await loadAll();
  } catch (err) {
    showMessage("reqActionMsg", "error", err.message);
  }
});

function renderHandoverModal(detail) {
  const c = detail.case;
  const allergyInfo = detail.allergy_info || {};
  const events = detail.events || [];
  document.getElementById("handoverModalTitle").textContent = `Handover · ${c.case_code}`;

  const allergyBanner = allergyInfo.has_allergy
    ? `<div class="alert alert-error" style="border:1.5px solid var(--danger)"><strong>⚠ ${escapeHtml(allergyInfo.allergy_warning)}</strong></div>`
    : `<p class="muted"><strong>Allergies on file:</strong> ${escapeHtml(allergyInfo.stored_allergies || "None recorded")}</p>`;

  const draftBadge = c.ai_is_fallback
    ? '<span class="chip warn">Plain template (AI fallback) — not a diagnosis</span>'
    : '<span class="chip info">AI draft, not a diagnosis</span>';

  document.getElementById("handoverModalBody").innerHTML = `
    ${allergyBanner}
    <p><strong>${escapeHtml(c.patient_name)}</strong> (${escapeHtml(c.age)} yrs, ${escapeHtml(c.sex)}) · ${escapeHtml(c.injury_type)}</p>
    <p class="muted"><strong>Priority:</strong> ${escapeHtml((c.final_severity || "").toUpperCase())} · <strong>Blood:</strong> ${escapeHtml(c.blood_group)}${c.needs_blood ? " (Bleeding)" : ""}</p>
    <div style="margin:12px 0;padding:14px;border:1px solid var(--border);border-radius:12px;background:var(--bg)">
      <div class="hospital-header" style="margin-bottom:8px">
        <div>
          <h3 style="margin:0">AI Handover Draft</h3>
          <div class="muted">Injury &amp; vitals only · No names/phones sent to AI · No medicines/doses.</div>
        </div>
        <button type="button" class="btn-sm" id="modalGenDraftBtn" data-case-id="${escapeHtml(c.id)}">
          ${c.ai_handover_draft ? "Regenerate Draft" : "Generate AI Draft"}
        </button>
      </div>
      <div id="modalDraftMsg"></div>
      ${
        c.ai_handover_draft
          ? `<div style="margin-bottom:8px">${draftBadge}</div>
             <pre style="white-space:pre-wrap;font-family:inherit;font-size:13px;margin:0;padding:12px;background:#fff;border:1px solid var(--border);border-radius:10px">${escapeHtml(c.ai_handover_draft)}</pre>`
          : '<p class="muted" style="margin:0">No draft generated yet. Click Generate AI Draft.</p>'
      }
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
        : '<p class="muted">No events recorded yet.</p>'
    }
  `;

  const genBtn = document.getElementById("modalGenDraftBtn");
  if (genBtn) {
    genBtn.addEventListener("click", async () => {
      genBtn.disabled = true;
      genBtn.textContent = "Generating...";
      showMessage("modalDraftMsg", "info", "Generating short handover draft...");
      try {
        const updated = await apiFetch(
          `/api/cases/${encodeURIComponent(genBtn.dataset.caseId)}/handover-draft`,
          { method: "POST" }
        );
        renderHandoverModal(updated);
      } catch (err) {
        showMessage("modalDraftMsg", "error", err.message);
        genBtn.disabled = false;
        genBtn.textContent = "Generate AI Draft";
      }
    });
  }
}

document.getElementById("casesBox").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-open-handover]");
  if (!btn) return;
  document.getElementById("handoverModal").classList.add("open");
  document.getElementById("handoverModalBody").innerHTML = '<p class="muted">Loading case handover...</p>';
  try {
    const detail = await apiFetch(`/api/cases/${encodeURIComponent(btn.dataset.openHandover)}`);
    renderHandoverModal(detail);
  } catch (err) {
    document.getElementById("handoverModalBody").innerHTML =
      `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
});

document.getElementById("closeHandoverBtn").addEventListener("click", () => {
  document.getElementById("handoverModal").classList.remove("open");
});

document.getElementById("logoutBtn").addEventListener("click", logout);
document.getElementById("refreshBtn").addEventListener("click", loadAll);

(async () => {
  currentUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!currentUser) return;

  document.getElementById("who").textContent =
    `${currentUser.full_name || currentUser.email} · ${roleLabel(currentUser.role)}`;

  if (currentUser.role === "super_admin" || currentUser.role === "ambulance") {
    document.getElementById("ambulanceLink").classList.remove("hidden");
  }
  if (currentUser.role === "super_admin" || currentUser.role === "hospital_admin") {
    document.getElementById("adminLink").classList.remove("hidden");
  }
  if (["doctor", "hospital_admin", "super_admin"].includes(currentUser.role)) {
    document.getElementById("dischargeNavLink").classList.remove("hidden");
  }

  const hints = {
    super_admin: "Super Admin: you can view and update any hospital, manage requests, or open the Admin Console.",
    hospital_admin: "Hospital Admin: click Update on your assigned hospital to edit beds, blood, doctors, and equipment.",
    doctor: "Doctor view: you see only your own hospital's requests — click Accept & Reserve or Reject above.",
    ambulance: "Ambulance view: check live Chennai hospital capacities or click New Ambulance Case to create an intake record.",
  };
  document.getElementById("roleHint").textContent = hints[currentUser.role] || "";
  document.getElementById("casesHint").textContent =
    currentUser.role === "doctor" || currentUser.role === "hospital_admin"
      ? "Filtered strictly to your assigned hospital (enforced by server + database Row Level Security)."
      : "Showing active demo cases across Chennai.";

  await loadAll();
  // Live countdown tick and 15-second auto-check for 2-minute timeouts
  setInterval(renderRequests, 5000);
  setInterval(loadAll, 15000);
})();
