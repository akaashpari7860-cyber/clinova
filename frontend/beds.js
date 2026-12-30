/* Clinova Bed Map Page (Phase 10) */

let bedUser = null;
let hospitalsCache = [];

function canEditBeds(hospitalId) {
  if (!bedUser) return false;
  if (bedUser.role === "super_admin") return true;
  if (
    (bedUser.role === "hospital_admin" || bedUser.role === "doctor") &&
    bedUser.hospital_id === hospitalId
  ) {
    return true;
  }
  return false;
}

function statusChip(status) {
  if (status === "free") return '<span class="chip ok">Free</span>';
  if (status === "booked") return '<span class="chip info">Booked</span>';
  return '<span class="chip warn">Cleaning</span>';
}

function renderBedTiles(containerId, beds, hospitalId) {
  const el = document.getElementById(containerId);
  if (!beds.length) {
    el.innerHTML = '<div class="alert alert-info">No beds seeded for this ward yet. Run sql/07_bed_map.sql in Supabase.</div>';
    return;
  }
  const editable = canEditBeds(hospitalId);
  el.innerHTML = beds
    .map((b) => {
      const caseInfo = b.case_code
        ? `<div class="muted" style="margin-top:4px">Case: <strong>${escapeHtml(b.case_code)}</strong></div>`
        : b.status === "booked"
        ? '<div class="muted" style="margin-top:4px">Occupied</div>'
        : b.status === "cleaning"
        ? '<div class="muted" style="margin-top:4px">Sanitizing / turnover</div>'
        : '<div class="muted" style="margin-top:4px">Ready for patient</div>';

      const buttons = editable
        ? `<div class="bed-actions">
             <button type="button" class="${b.status === "free" ? "" : "btn-secondary"}" data-bed-id="${escapeHtml(b.id)}" data-status="free" ${b.status === "free" ? "disabled" : ""}>Free</button>
             <button type="button" class="${b.status === "booked" ? "" : "btn-secondary"}" data-bed-id="${escapeHtml(b.id)}" data-status="booked" ${b.status === "booked" ? "disabled" : ""}>Booked</button>
             <button type="button" class="${b.status === "cleaning" ? "" : "btn-secondary"}" data-bed-id="${escapeHtml(b.id)}" data-status="cleaning" ${b.status === "cleaning" ? "disabled" : ""}>Cleaning</button>
           </div>`
        : "";

      return `
        <div class="bed-tile status-${escapeHtml(b.status)}">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <div class="bed-code">${escapeHtml(b.bed_code)}</div>
            ${statusChip(b.status)}
          </div>
          ${caseInfo}
          ${buttons}
        </div>`;
    })
    .join("");
}

async function loadBeds() {
  const hid = document.getElementById("hospitalSelect").value;
  if (!hid) return;
  showMessage("bedPageMsg", "", "");
  document.getElementById("bedPermissionHint").textContent = canEditBeds(hid)
    ? "You can switch any bed between Free, Booked, and Cleaning. Hospital dashboard counts sync automatically."
    : "Read-only view for this hospital. Only Super Admin or this hospital's Doctor/Admin can change bed statuses.";

  try {
    const data = await apiFetch(`/api/hospitals/${encodeURIComponent(hid)}/beds`);
    document.getElementById("cntFree").textContent = data.counts.free;
    document.getElementById("cntBooked").textContent = data.counts.booked;
    document.getElementById("cntCleaning").textContent = data.counts.cleaning;

    const icu = (data.beds || []).filter((b) => b.bed_type === "icu");
    const trauma = (data.beds || []).filter((b) => b.bed_type === "trauma");
    renderBedTiles("icuBedsGrid", icu, hid);
    renderBedTiles("traumaBedsGrid", trauma, hid);
  } catch (err) {
    showMessage("bedPageMsg", "error", err.message);
    document.getElementById("icuBedsGrid").innerHTML = '<p class="muted">Could not load ICU beds.</p>';
    document.getElementById("traumaBedsGrid").innerHTML = '<p class="muted">Could not load trauma beds.</p>';
  }
}

async function handleBedClick(e) {
  const btn = e.target.closest("[data-bed-id]");
  if (!btn) return;
  const hid = document.getElementById("hospitalSelect").value;
  const bedId = btn.dataset.bedId;
  const nextStatus = btn.dataset.status;
  btn.disabled = true;
  showMessage("bedPageMsg", "info", `Updating bed to ${nextStatus}...`);
  try {
    await apiFetch(
      `/api/hospitals/${encodeURIComponent(hid)}/beds/${encodeURIComponent(bedId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      }
    );
    showMessage("bedPageMsg", "ok", `Bed updated to ${nextStatus.toUpperCase()}. Hospital free-bed counts synced.`);
    await loadBeds();
  } catch (err) {
    showMessage("bedPageMsg", "error", err.message);
    await loadBeds();
  }
}

document.getElementById("icuBedsGrid").addEventListener("click", handleBedClick);
document.getElementById("traumaBedsGrid").addEventListener("click", handleBedClick);
document.getElementById("hospitalSelect").addEventListener("change", loadBeds);
document.getElementById("refreshBtn").addEventListener("click", loadBeds);
document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  bedUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!bedUser) return;
  document.getElementById("who").textContent =
    `${bedUser.full_name || bedUser.email} · ${roleLabel(bedUser.role)}`;

  try {
    hospitalsCache = await apiFetch("/api/hospitals");
    const sel = document.getElementById("hospitalSelect");
    sel.innerHTML = hospitalsCache
      .map(
        (h) =>
          `<option value="${escapeHtml(h.id)}">${escapeHtml(h.name)} (${escapeHtml(h.area)})</option>`
      )
      .join("");
    if (bedUser.hospital_id && hospitalsCache.some((h) => h.id === bedUser.hospital_id)) {
      sel.value = bedUser.hospital_id;
    }
    await loadBeds();
  } catch (err) {
    showMessage("bedPageMsg", "error", err.message);
  }
})();
