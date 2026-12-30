/* Clinova Phase 15: Low Blood & Medicine Stock Alerts */

let currentUser = null;
let hospitalsCache = [];
let selectedFilterHospitalId = "";
let selectedInventoryHospitalId = "";

function canEditHospitalStock(hospitalId) {
  if (!currentUser || !hospitalId) return false;
  if (currentUser.role === "super_admin") return true;
  return currentUser.role === "hospital_admin" && currentUser.hospital_id === hospitalId;
}

function renderSummary(data) {
  const s = (data && data.summary) || {};
  document.getElementById("statTotal").textContent = s.total_alerts ?? 0;
  document.getElementById("statCritical").textContent = s.critical_count ?? 0;
  document.getElementById("statBlood").textContent = s.low_blood_count ?? 0;
  document.getElementById("statMedicine").textContent = s.low_medicine_count ?? 0;

  const updatedEl = document.getElementById("lastUpdatedBadge");
  updatedEl.textContent = data && data.evaluated_at
    ? `Updated ${formatDateTime(data.evaluated_at)}`
    : "Updated just now";

  const badge = document.getElementById("alertsCountBadge");
  const total = s.total_alerts || 0;
  if (total === 0) {
    badge.textContent = "All Stock Healthy";
    badge.className = "chip ok";
  } else if ((s.critical_count || 0) > 0) {
    badge.textContent = `${total} Alert${total > 1 ? "s" : ""} (${s.critical_count} Critical)`;
    badge.className = "chip danger";
  } else {
    badge.textContent = `${total} Low Stock Alert${total > 1 ? "s" : ""}`;
    badge.className = "chip warn";
  }
}

function renderAlertsList(data) {
  const box = document.getElementById("alertsListBox");
  const alerts = (data && data.all_alerts) || [];
  let missingNote = "";
  if (data && data.medicine_table_missing) {
    missingNote =
      '<div class="alert alert-warn">Medicine stock table is not set up in Supabase yet. Run <strong>sql/11_medicine_stock.sql</strong> in Supabase SQL Editor to enable medicine stock alerts. Blood alerts are shown below.</div>';
  }

  if (!alerts.length) {
    box.innerHTML =
      missingNote +
      '<div class="alert alert-ok" style="margin-bottom:0">All blood groups and emergency medicines are above their minimum thresholds for the selected view.</div>';
    return;
  }

  box.innerHTML =
    missingNote +
    `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Urgency</th>
            <th>Type</th>
            <th>Hospital</th>
            <th>Item</th>
            <th>Stock / Threshold</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          ${alerts
            .map((a) => {
              const sevCls = a.level === "critical" ? "danger" : "warn";
              const sevText = a.level === "critical" ? "OUT OF STOCK" : "LOW STOCK";
              const typeLabel = a.item_type === "blood" ? "Blood" : `Medicine (${a.category || "Emergency"})`;
              return `
                <tr>
                  <td><span class="chip ${sevCls}">${sevText}</span></td>
                  <td>${escapeHtml(typeLabel)}</td>
                  <td><strong>${escapeHtml(a.hospital_name)}</strong><div class="muted">${escapeHtml(a.area || "")}</div></td>
                  <td><strong>${escapeHtml(a.item_name)}</strong></td>
                  <td><strong>${escapeHtml(a.units_available)} ${escapeHtml(a.unit_label || "units")}</strong> <span class="muted">(min ${escapeHtml(a.min_threshold)})</span></td>
                  <td class="muted">${escapeHtml(a.message)}</td>
                </tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

function renderBloodInventory(hosp) {
  const box = document.getElementById("bloodTableBox");
  const rows = (hosp && hosp.blood_inventory) || [];
  if (!rows.length) {
    box.innerHTML = '<div class="alert alert-info">No blood inventory rows found for this hospital.</div>';
    return;
  }

  box.innerHTML = `
    <div class="chips" style="margin:6px 0 4px">
      ${rows
        .map((b) => {
          const u = Number(b.units_available) || 0;
          const cls = u === 0 ? "danger" : u <= 2 ? "warn" : "ok";
          const tag = u === 0 ? "OUT" : u <= 2 ? "LOW" : "OK";
          return `<span class="chip ${cls}">${escapeHtml(b.blood_group)}: <strong>${u}</strong> u (${tag})</span>`;
        })
        .join("")}
    </div>`;
}

function renderMedicineTable(medicines, editable) {
  const box = document.getElementById("medicineTableBox");
  if (!medicines.length) {
    box.innerHTML = '<div class="alert alert-info">No medicine or supply rows recorded for this hospital yet.</div>';
    return;
  }

  box.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Item</th>
            <th>Category</th>
            <th>Available</th>
            <th>Min Threshold</th>
            <th>Status</th>
            <th>Updated</th>
            ${editable ? "<th>Quick Restock</th>" : ""}
          </tr>
        </thead>
        <tbody>
          ${medicines
            .map((m) => {
              const u = Number(m.units_available) || 0;
              const th = Number(m.min_threshold) || 0;
              const cls = u === 0 ? "danger" : u <= th ? "warn" : "ok";
              const statusTxt = u === 0 ? "OUT OF STOCK" : u <= th ? "LOW STOCK" : "OK";
              const editCell = editable
                ? `
                  <td>
                    <div class="nav-actions" style="gap:6px">
                      <input type="number" min="0" max="10000" value="${u}" style="width:82px;padding:5px 8px" data-med-units-input="${escapeHtml(m.medicine_name)}">
                      <button type="button" class="btn-sm"
                        data-save-med="${escapeHtml(m.medicine_name)}"
                        data-med-cat="${escapeHtml(m.category || "Emergency")}"
                        data-med-th="${th}"
                        data-med-label="${escapeHtml(m.unit_label || "units")}">
                        Save
                      </button>
                    </div>
                  </td>`
                : "";
              return `
                <tr>
                  <td><strong>${escapeHtml(m.medicine_name)}</strong></td>
                  <td>${escapeHtml(m.category || "Emergency")}</td>
                  <td><strong>${u}</strong> ${escapeHtml(m.unit_label || "units")}</td>
                  <td>${th} ${escapeHtml(m.unit_label || "units")}</td>
                  <td><span class="chip ${cls}">${statusTxt}</span></td>
                  <td class="muted">${escapeHtml(formatDateTime(m.updated_at))}</td>
                  ${editCell}
                </tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

async function loadInventoryForSelectedHospital() {
  const hosp = hospitalsCache.find((h) => h.id === selectedInventoryHospitalId);
  if (!hosp) return;

  const editable = canEditHospitalStock(hosp.id);
  document.getElementById("bloodRestockForm").classList.toggle("hidden", !editable);
  document.getElementById("addMedicineForm").classList.toggle("hidden", !editable);
  document.getElementById("inventoryTitleHint").textContent = editable
    ? `You can update blood and medicine quantities for ${hosp.name}. Changes clear alerts immediately.`
    : `Read-only view for ${hosp.name}. Only Super Admin or this hospital's Hospital Admin can update stock.`;

  renderBloodInventory(hosp);

  try {
    const medicines = await apiFetch(`/api/hospitals/${encodeURIComponent(hosp.id)}/medicines`);
    renderMedicineTable(medicines, editable);
  } catch (err) {
    document.getElementById("medicineTableBox").innerHTML =
      `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function loadAll() {
  showMessage("stockPageMsg", "", "");
  try {
    const qs = selectedFilterHospitalId
      ? `?hospital_id=${encodeURIComponent(selectedFilterHospitalId)}`
      : "";
    const [hospitals, alertsData] = await Promise.all([
      apiFetch("/api/hospitals"),
      apiFetch(`/api/stock-alerts${qs}`),
    ]);
    hospitalsCache = hospitals;

    const filterSel = document.getElementById("hospitalFilter");
    const invSel = document.getElementById("inventoryHospitalSelect");
    if (!filterSel.options.length) {
      filterSel.innerHTML =
        '<option value="">All Chennai Hospitals</option>' +
        hospitals
          .map((h) => `<option value="${escapeHtml(h.id)}">${escapeHtml(h.name)}</option>`)
          .join("");
      filterSel.value = selectedFilterHospitalId;
    }
    if (!invSel.options.length) {
      invSel.innerHTML = hospitals
        .map((h) => `<option value="${escapeHtml(h.id)}">${escapeHtml(h.name)}</option>`)
        .join("");
      if (!selectedInventoryHospitalId && hospitals.length) {
        selectedInventoryHospitalId = currentUser.hospital_id || hospitals[0].id;
      }
      invSel.value = selectedInventoryHospitalId;
    }

    renderSummary(alertsData);
    renderAlertsList(alertsData);
    await loadInventoryForSelectedHospital();
  } catch (err) {
    showMessage("stockPageMsg", "error", err.message);
  }
}

document.getElementById("hospitalFilter").addEventListener("change", async (e) => {
  selectedFilterHospitalId = e.target.value;
  if (selectedFilterHospitalId) {
    selectedInventoryHospitalId = selectedFilterHospitalId;
    document.getElementById("inventoryHospitalSelect").value = selectedInventoryHospitalId;
  }
  await loadAll();
});

document.getElementById("inventoryHospitalSelect").addEventListener("change", async (e) => {
  selectedInventoryHospitalId = e.target.value;
  showMessage("inventoryActionMsg", "", "");
  await loadInventoryForSelectedHospital();
});

document.getElementById("bloodRestockForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedInventoryHospitalId) return;
  const bg = document.getElementById("restockBloodGroup").value;
  const units = Number(document.getElementById("restockBloodUnits").value);
  showMessage("inventoryActionMsg", "info", `Updating ${bg} blood stock...`);
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(selectedInventoryHospitalId)}/blood/${encodeURIComponent(bg)}`,
      { method: "PUT", body: JSON.stringify({ units_available: units }) }
    );
    showMessage("inventoryActionMsg", "ok", `Updated ${bg} blood stock to ${units} units.`);
    await loadAll();
  } catch (err) {
    showMessage("inventoryActionMsg", "error", err.message);
  }
});

document.getElementById("medicineTableBox").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-save-med]");
  if (!btn || !selectedInventoryHospitalId) return;
  const medName = btn.dataset.saveMed;
  const row = btn.closest("tr");
  const input = row ? row.querySelector("[data-med-units-input]") : null;
  if (!input) return;
  const units = Number(input.value);
  btn.disabled = true;
  showMessage("inventoryActionMsg", "info", `Updating ${medName}...`);
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(selectedInventoryHospitalId)}/medicines`,
      {
        method: "PUT",
        body: JSON.stringify({
          items: [
            {
              medicine_name: medName,
              category: btn.dataset.medCat || "Emergency",
              units_available: units,
              min_threshold: Number(btn.dataset.medTh || 5),
              unit_label: btn.dataset.medLabel || "units",
            },
          ],
        }),
      }
    );
    showMessage("inventoryActionMsg", "ok", `Updated ${medName} to ${units} ${btn.dataset.medLabel || "units"}.`);
    await loadAll();
  } catch (err) {
    showMessage("inventoryActionMsg", "error", err.message);
    btn.disabled = false;
  }
});

document.getElementById("addMedicineForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedInventoryHospitalId) return;
  const payload = {
    items: [
      {
        medicine_name: document.getElementById("medName").value.trim(),
        category: document.getElementById("medCategory").value,
        units_available: Number(document.getElementById("medUnits").value),
        min_threshold: Number(document.getElementById("medThreshold").value),
        unit_label: document.getElementById("medUnitLabel").value.trim() || "units",
      },
    ],
  };
  showMessage("inventoryActionMsg", "info", "Saving medicine stock...");
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(selectedInventoryHospitalId)}/medicines`,
      { method: "PUT", body: JSON.stringify(payload) }
    );
    showMessage("inventoryActionMsg", "ok", `Saved ${payload.items[0].medicine_name}.`);
    document.getElementById("medName").value = "";
    await loadAll();
  } catch (err) {
    showMessage("inventoryActionMsg", "error", err.message);
  }
});

document.getElementById("refreshBtn").addEventListener("click", loadAll);
document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  currentUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!currentUser) return;

  document.getElementById("who").textContent =
    `${currentUser.full_name || currentUser.email} · ${roleLabel(currentUser.role)}`;

  if (currentUser.hospital_id) {
    selectedFilterHospitalId = currentUser.hospital_id;
    selectedInventoryHospitalId = currentUser.hospital_id;
  }

  await loadAll();
})();
