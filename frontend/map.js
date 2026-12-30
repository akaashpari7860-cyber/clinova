/* Clinova Live Map, Alerts & Mass Accident Mode (Phase 9) */

let mapUser = null;
let leafletMap = null;
let hospitalLayer = null;
let routeLayer = null;
let activeCasesCache = [];

function initLeafletMap() {
  if (typeof L === "undefined") {
    showMessage(
      "mapFallbackBanner",
      "warn",
      "Leaflet map library could not load (offline or blocked). Live routes, hospitals, and alerts still work in the tables below."
    );
    document.getElementById("mapCanvas").style.display = "none";
    return false;
  }
  if (leafletMap) return true;
  leafletMap = L.map("mapCanvas").setView([13.035, 80.23], 12);
  const tiles = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: "&copy; OpenStreetMap contributors",
  });
  tiles.on("tileerror", () => {
    showMessage(
      "mapFallbackBanner",
      "warn",
      "OpenStreetMap tiles are slow or unavailable. Pins, routes, and the tables below still work."
    );
  });
  tiles.addTo(leafletMap);
  hospitalLayer = L.layerGroup().addTo(leafletMap);
  routeLayer = L.layerGroup().addTo(leafletMap);
  return true;
}

function renderShadowBox(shadow) {
  const box = document.getElementById("mapShadowBox");
  const alerts = (shadow && shadow.alerts) || [];
  if (!alerts.length) {
    box.innerHTML = '<div class="alert alert-ok" style="margin-bottom:0">All Chennai hospitals have free ICU beds above incoming critical count.</div>';
    return;
  }
  box.innerHTML = alerts
    .map((a) => {
      const cls = a.level === "exhausted" ? "alert-error" : "alert-warn";
      return `<div class="alert ${cls}" style="margin-bottom:8px">${escapeHtml(a.message)}</div>`;
    })
    .join("");
}

function renderAlertsBox(alerts) {
  const box = document.getElementById("mapAlertsBox");
  if (!alerts || !alerts.length) {
    box.innerHTML = '<p class="muted" style="margin:0">No active warning alerts right now.</p>';
    return;
  }
  box.innerHTML = alerts
    .slice(0, 6)
    .map((a) => {
      const cls = a.status === "error" ? "alert-error" : "alert-warn";
      return `
        <div class="alert ${cls}" style="margin-bottom:8px">
          <strong>${escapeHtml(a.step_name)}</strong>${a.case_code ? ` · ${escapeHtml(a.case_code)}` : ""}:
          ${escapeHtml(a.message)}
          <div class="muted">${escapeHtml(formatDateTime(a.created_at))}</div>
        </div>`;
    })
    .join("");
}

function renderMapPins(hospitals, cases) {
  if (!initLeafletMap()) return;
  hospitalLayer.clearLayers();
  routeLayer.clearLayers();

  for (const h of hospitals) {
    const color =
      h.shadow_level === "exhausted"
        ? "#b91c1c"
        : h.shadow_level === "shortage"
        ? "#d97706"
        : "#1d4ed8";

    L.circleMarker([h.lat, h.lng], {
      radius: 10,
      color: "#ffffff",
      weight: 2,
      fillColor: color,
      fillOpacity: 0.95,
    })
      .bindPopup(
        `<strong>${escapeHtml(h.name)}</strong><br>` +
          `${escapeHtml(h.area)}<br>` +
          `ICU: ${h.icu_beds_available}/${h.icu_beds_total} · Trauma: ${h.trauma_beds_available}/${h.trauma_beds_total}<br>` +
          `ORs: ${h.operating_rooms_available} · Vents: ${h.ventilators_available}<br>` +
          `Incoming high-severity: ${h.incoming_critical_cases}`
      )
      .addTo(hospitalLayer);
  }

  for (const c of cases) {
    const pColor =
      c.final_severity === "high" ? "#dc2626" : c.final_severity === "medium" ? "#d97706" : "#059669";
    L.circleMarker([c.pickup_lat, c.pickup_lng], {
      radius: 6,
      color: pColor,
      weight: 2,
      fillColor: "#ffffff",
      fillOpacity: 1,
    })
      .bindPopup(
        `<strong>${escapeHtml(c.case_code)}</strong> (${escapeHtml((c.final_severity || "").toUpperCase())})<br>` +
          `${escapeHtml(c.patient_name)} · ${escapeHtml(c.injury_type)}<br>` +
          `Assigned: ${escapeHtml(c.assigned_hospital_name || "CALL CONTROL ROOM")}`
      )
      .addTo(routeLayer);

    if (c.hospital_lat !== null && c.hospital_lng !== null) {
      L.polyline(
        [
          [c.pickup_lat, c.pickup_lng],
          [c.hospital_lat, c.hospital_lng],
        ],
        {
          color: c.final_severity === "high" ? "#1d4ed8" : "#64748b",
          weight: 2.5,
          opacity: 0.55,
          dashArray: "6 6",
        }
      ).addTo(routeLayer);
    }
  }
}

async function drawSingleRoute(caseId) {
  const c = activeCasesCache.find((x) => x.id === caseId);
  if (!c || c.hospital_lat === null || c.hospital_lng === null) return;
  const chip = document.getElementById("routeStatusChip");
  chip.textContent = `Loading route for ${c.case_code}...`;
  try {
    const route = await apiFetch(
      `/api/map/route?from_lat=${encodeURIComponent(c.pickup_lat)}&from_lng=${encodeURIComponent(c.pickup_lng)}&to_lat=${encodeURIComponent(c.hospital_lat)}&to_lng=${encodeURIComponent(c.hospital_lng)}`
    );
    chip.textContent = `${c.case_code}: ${route.label}`;
    chip.className = route.is_estimate ? "chip warn" : "chip ok";

    if (initLeafletMap()) {
      const line = L.polyline(route.coordinates, {
        color: route.is_estimate ? "#d97706" : "#1d4ed8",
        weight: 5,
        opacity: 0.95,
        dashArray: route.is_estimate ? "8 8" : null,
      }).addTo(routeLayer);
      line.bindPopup(
        `<strong>${escapeHtml(c.case_code)} → ${escapeHtml(c.assigned_hospital_name || "")}</strong><br>${escapeHtml(route.label)} (${escapeHtml(route.distance_km)} km)`
      ).openPopup();
      leafletMap.fitBounds(line.getBounds(), { padding: [45, 45] });
    }
  } catch (err) {
    chip.textContent = "Route fallback";
    chip.className = "chip warn";
  }
}

function renderRoutesTable(cases) {
  const box = document.getElementById("routesTable");
  if (!cases.length) {
    box.innerHTML = '<div class="alert alert-info">No active ambulance routes right now. Create a case or trigger Mass Accident Mode.</div>';
    return;
  }
  box.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Case</th>
            <th>Patient (Fake)</th>
            <th>Priority</th>
            <th>Assigned Hospital</th>
            <th>Travel</th>
            <th>Route</th>
          </tr>
        </thead>
        <tbody>
          ${cases
            .map((c) => {
              const sevCls =
                c.final_severity === "high" ? "danger" : c.final_severity === "medium" ? "warn" : "ok";
              const travelTxt =
                c.travel_minutes !== null && c.travel_minutes !== undefined
                  ? `${c.travel_is_estimate ? "~" : ""}${Math.round(Number(c.travel_minutes))} min${c.travel_is_estimate ? " (estimate)" : ""}`
                  : "—";
              return `
                <tr>
                  <td><strong>${escapeHtml(c.case_code)}</strong></td>
                  <td>${escapeHtml(c.patient_name)}<div class="muted">${escapeHtml(c.injury_type)}</div></td>
                  <td><span class="chip ${sevCls}">${escapeHtml((c.final_severity || "").toUpperCase())}</span></td>
                  <td>${
                    c.status === "manual_control_room"
                      ? '<span class="chip danger">CALL CONTROL ROOM</span>'
                      : escapeHtml(c.assigned_hospital_name || "Unassigned")
                  }</td>
                  <td>${escapeHtml(travelTxt)}</td>
                  <td>${
                    c.hospital_lat !== null
                      ? `<button type="button" class="btn-secondary btn-sm" data-route-case="${escapeHtml(c.id)}">Show Route</button>`
                      : '<span class="muted">—</span>'
                  }</td>
                </tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

async function loadOverview() {
  showMessage("mapError", "", "");
  try {
    const data = await apiFetch("/api/map/overview");
    activeCasesCache = data.active_cases || [];
    document.getElementById("routeStatusChip").textContent = `${activeCasesCache.length} active case(s)`;
    document.getElementById("routeStatusChip").className = "chip info";
    renderShadowBox(data.shadow_mode);
    renderAlertsBox(data.alerts);
    renderMapPins(data.hospitals || [], activeCasesCache);
    renderRoutesTable(activeCasesCache);
  } catch (err) {
    showMessage("mapError", "error", err.message);
  }
}

document.getElementById("routesTable").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-route-case]");
  if (btn) drawSingleRoute(btn.dataset.routeCase);
});

document.getElementById("triggerMcBtn").addEventListener("click", async () => {
  const btn = document.getElementById("triggerMcBtn");
  const [incident_name, latStr, lngStr] = document.getElementById("mcPreset").value.split("|");
  btn.disabled = true;
  showMessage("mcMsg", "info", "Spreading 20 fake patients across Chennai hospitals (most serious first)...");
  try {
    const res = await apiFetch("/api/mass-accident/simulate", {
      method: "POST",
      body: JSON.stringify({
        incident_name,
        lat: Number(latStr),
        lng: Number(lngStr),
        patient_count: 20,
      }),
    });
    showMessage(
      "mcMsg",
      res.control_room_count > 0 ? "warn" : "ok",
      `Created ${res.total_patients} fake patients (High: ${res.by_severity.high}, Medium: ${res.by_severity.medium}, Low: ${res.by_severity.low}). Assigned: ${res.assigned_count}, Control Room overflow: ${res.control_room_count}.`
    );
    const chips = (res.by_hospital || [])
      .map(
        (h) =>
          `<span class="chip info">${escapeHtml(h.hospital_name)}: <strong>${h.total}</strong> (H:${h.high} M:${h.medium} L:${h.low})</span>`
      )
      .join("");
    document.getElementById("mcSummary").innerHTML =
      `<div class="muted" style="margin-bottom:6px"><strong>Distribution across hospitals (most serious assigned first):</strong></div><div class="chips">${chips}</div>`;
    await loadOverview();
  } catch (err) {
    showMessage("mcMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("clearMcBtn").addEventListener("click", async () => {
  const btn = document.getElementById("clearMcBtn");
  btn.disabled = true;
  showMessage("mcMsg", "info", "Clearing mass accident demo batch...");
  try {
    const res = await apiFetch("/api/mass-accident/clear-demo", { method: "POST" });
    showMessage("mcMsg", "ok", `Cleared ${res.cleared_count} fake mass-accident demo case(s).`);
    document.getElementById("mcSummary").innerHTML = "";
    await loadOverview();
  } catch (err) {
    showMessage("mcMsg", "error", err.message);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("refreshBtn").addEventListener("click", loadOverview);
document.getElementById("logoutBtn").addEventListener("click", logout);

(async () => {
  mapUser = await requireAuth(["ambulance", "doctor", "hospital_admin", "super_admin"]);
  if (!mapUser) return;
  document.getElementById("who").textContent =
    `${mapUser.full_name || mapUser.email} · ${roleLabel(mapUser.role)}`;
  if (mapUser.role === "ambulance" || mapUser.role === "super_admin") {
    document.getElementById("ambNavLink").classList.remove("hidden");
    document.getElementById("massAccidentCard").classList.remove("hidden");
  }
  await loadOverview();
  setInterval(loadOverview, 12000);
})();
