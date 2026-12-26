/* Clinova Admin Console (Phase 1) */

let adminUser = null;
let hospitalsList = [];

function toggleHospitalPicker() {
  const role = document.getElementById("stRole").value;
  const row = document.getElementById("stHospRow");
  if (role === "doctor" || role === "hospital_admin") {
    row.classList.remove("hidden");
  } else {
    row.classList.add("hidden");
  }
}

async function loadAdminData() {
  showMessage("adminError", "", "");
  try {
    const [hospitals, cases, users] = await Promise.all([
      apiFetch("/api/hospitals"),
      apiFetch("/api/cases"),
      apiFetch("/api/admin/users"),
    ]);
    hospitalsList = hospitals;
    const hospMap = Object.fromEntries(hospitals.map((h) => [h.id, h.name]));

    const caseSel = document.getElementById("linkCase");
    if (!cases.length) {
      caseSel.innerHTML = '<option value="">No cases available</option>';
    } else {
      caseSel.innerHTML = cases
        .map(
          (c) =>
            `<option value="${escapeHtml(c.id)}">${escapeHtml(c.case_code)} — ${escapeHtml(c.patient_name)} (${escapeHtml(c.injury_type)})</option>`
        )
        .join("");
    }

    const hospSel = document.getElementById("stHospital");
    hospSel.innerHTML = hospitals
      .map((h) => `<option value="${escapeHtml(h.id)}">${escapeHtml(h.name)}</option>`)
      .join("");

    const usersBox = document.getElementById("usersBox");
    if (!users.length) {
      usersBox.innerHTML = '<p class="muted">No users found.</p>';
    } else {
      usersBox.innerHTML = `
        <table>
          <thead>
            <tr><th>Name</th><th>Email</th><th>Role</th><th>Assigned Hospital</th></tr>
          </thead>
          <tbody>
            ${users
              .map(
                (u) => `
                <tr>
                  <td>${escapeHtml(u.full_name || "—")}</td>
                  <td>${escapeHtml(u.email)}</td>
                  <td><span class="chip info">${escapeHtml(roleLabel(u.role))}</span></td>
                  <td>${escapeHtml(hospMap[u.hospital_id] || "—")}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>`;
    }
  } catch (err) {
    showMessage("adminError", "error", err.message);
  }
}

document.getElementById("stRole").addEventListener("change", toggleHospitalPicker);

document.getElementById("linkForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const caseId = document.getElementById("linkCase").value;
  if (!caseId) {
    showMessage("linkMsg", "error", "Please select a patient case first.");
    return;
  }
  showMessage("linkMsg", "info", "Linking patient account...");
  try {
    const res = await apiFetch("/api/admin/link-patient", {
      method: "POST",
      body: JSON.stringify({
        patient_email: document.getElementById("linkEmail").value.trim(),
        case_id: caseId,
      }),
    });
    showMessage("linkMsg", "ok", `Linked ${res.patient_email} to case ${res.case.case_code}.`);
    document.getElementById("linkEmail").value = "";
  } catch (err) {
    showMessage("linkMsg", "error", err.message);
  }
});

document.getElementById("staffForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const role = document.getElementById("stRole").value;
  const hospitalId =
    role === "doctor" || role === "hospital_admin"
      ? document.getElementById("stHospital").value
      : null;

  showMessage("staffMsg", "info", "Creating staff account...");
  try {
    const created = await apiFetch("/api/admin/users", {
      method: "POST",
      body: JSON.stringify({
        full_name: document.getElementById("stName").value.trim(),
        email: document.getElementById("stEmail").value.trim(),
        password: document.getElementById("stPass").value,
        role,
        hospital_id: hospitalId,
      }),
    });
    showMessage("staffMsg", "ok", `Created ${roleLabel(created.role)}: ${created.email}`);
    document.getElementById("staffForm").reset();
    toggleHospitalPicker();
    await loadAdminData();
  } catch (err) {
    showMessage("staffMsg", "error", err.message);
  }
});

document.getElementById("hospForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const icu = Number(document.getElementById("hIcu").value);
  const tr = Number(document.getElementById("hTrauma").value);
  const orCount = Number(document.getElementById("hOr").value);
  const vent = Number(document.getElementById("hVent").value);

  showMessage("hospMsg", "info", "Adding hospital...");
  try {
    const created = await apiFetch("/api/hospitals", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("hName").value.trim(),
        area: document.getElementById("hArea").value.trim(),
        address: document.getElementById("hArea").value.trim() + " (Fake Address)",
        phone: document.getElementById("hPhone").value.trim(),
        lat: Number(document.getElementById("hLat").value),
        lng: Number(document.getElementById("hLng").value),
        icu_beds_total: icu,
        icu_beds_available: icu,
        trauma_beds_total: tr,
        trauma_beds_available: tr,
        operating_rooms_total: orCount,
        operating_rooms_available: orCount,
        ventilators_total: vent,
        ventilators_available: vent,
      }),
    });
    showMessage("hospMsg", "ok", `Added hospital: ${created.name}`);
    document.getElementById("hospForm").reset();
    await loadAdminData();
  } catch (err) {
    showMessage("hospMsg", "error", err.message);
  }
});

document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  adminUser = await requireAuth(["hospital_admin", "super_admin"]);
  if (!adminUser) return;
  document.getElementById("who").textContent =
    `${adminUser.full_name || adminUser.email} · ${roleLabel(adminUser.role)}`;
  if (adminUser.role === "super_admin") {
    document.getElementById("superAdminSections").classList.remove("hidden");
  }
  toggleHospitalPicker();
  await loadAdminData();
})();
