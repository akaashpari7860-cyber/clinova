"""Deterministic hospital matching & travel-time estimation (never AI).

Prototype - fake data - not for real medical use.

Rules:
1. Remove any hospital lacking:
   - needed specialist (available doctor matching injury type),
   - needed bed (ICU bed if High severity; trauma bed otherwise),
   - compatible red blood cells (if patient is bleeding / needs_blood).
2. Rank qualifying hospitals by travel time first, then capacity.
3. Red cell compatibility (patient -> acceptable donor units, preferred order):
   - O-      : O-
   - O+      : O+, O-
   - A-      : A-, O-
   - A+      : A+, A-, O+, O-
   - B-      : B-, O-
   - B+      : B+, B-, O+, O-
   - AB-     : AB-, A-, B-, O-
   - AB+     : AB+, AB-, A+, A-, B+, B-, O+, O-
   - Unknown : O- only
4. Travel time uses OSRM public demo server; if OSRM fails, falls back
   to straight-line Haversine distance and clearly labels it "estimate".
5. If no hospital qualifies, returns a loud warning to call the control room.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Optional

import httpx

COMPATIBLE_RED_CELLS: dict[str, tuple[str, ...]] = {
    "O-": ("O-",),
    "O+": ("O+", "O-"),
    "A-": ("A-", "O-"),
    "A+": ("A+", "A-", "O+", "O-"),
    "B-": ("B-", "O-"),
    "B+": ("B+", "B-", "O+", "O-"),
    "AB-": ("AB-", "A-", "B-", "O-"),
    "AB+": ("AB+", "AB-", "A+", "A-", "B+", "B-", "O+", "O-"),
    "Unknown": ("O-",),
}

INJURY_SPECIALTY_MAP: dict[str, str] = {
    "Road Traffic Accident": "Trauma Surgeon",
    "Severe Bleeding / Stab Wound": "Trauma Surgeon",
    "Head / Brain Injury": "Neurosurgeon",
    "Stroke / Neurological": "Neurosurgeon",
    "Chest Pain / Cardiac": "Cardiologist",
    "Severe Burns": "Burn Specialist",
    "Fracture / Orthopedic Trauma": "Orthopedic Surgeon",
    "Breathing Difficulty / Respiratory": "Emergency Physician",
    "General Emergency": "Emergency Physician",
}

URBAN_FALLBACK_KMH = 30.0


def get_compatible_blood_groups(patient_blood_group: str) -> tuple[str, ...]:
    """Return compatible red cell donor groups in safe preference order."""
    return COMPATIBLE_RED_CELLS.get(patient_blood_group or "Unknown", ("O-",))


def get_needed_specialty(injury_type: str) -> str:
    """Map emergency/injury type to the required on-duty specialist."""
    return INJURY_SPECIALTY_MAP.get((injury_type or "").strip(), "Emergency Physician")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle straight-line distance in kilometers."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def straight_line_travel_estimate(
    lat1: float, lng1: float, lat2: float, lng2: float
) -> dict[str, Any]:
    """Fallback straight-line travel time estimate when OSRM is unavailable."""
    dist_km = round(haversine_km(lat1, lng1, lat2, lng2), 2)
    minutes = max(2.0, round((dist_km / URBAN_FALLBACK_KMH) * 60.0, 1))
    return {
        "minutes": minutes,
        "distance_km": dist_km,
        "is_estimate": True,
        "label": f"~{int(round(minutes))} minutes away (estimate)",
    }


def fetch_travel_time(
    pickup_lat: float,
    pickup_lng: float,
    hosp_lat: float,
    hosp_lng: float,
    *,
    osrm_base_url: str = "https://router.project-osrm.org",
    use_osrm: bool = True,
    timeout: float = 2.5,
) -> dict[str, Any]:
    """Query OSRM public demo server; always fall back to straight-line estimate on any error."""
    if not use_osrm or not osrm_base_url:
        return straight_line_travel_estimate(pickup_lat, pickup_lng, hosp_lat, hosp_lng)

    url = (
        f"{osrm_base_url.rstrip('/')}/route/v1/driving/"
        f"{pickup_lng},{pickup_lat};{hosp_lng},{hosp_lat}"
    )
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url, params={"overview": "false"})
            if resp.status_code == 200:
                data = resp.json()
                routes = data.get("routes") or []
                if routes and routes[0].get("duration") is not None:
                    minutes = max(1.0, round(float(routes[0]["duration"]) / 60.0, 1))
                    dist_km = round(float(routes[0].get("distance", 0.0)) / 1000.0, 2)
                    return {
                        "minutes": minutes,
                        "distance_km": dist_km,
                        "is_estimate": False,
                        "label": f"{int(round(minutes))} minutes away",
                    }
    except Exception:
        pass

    return straight_line_travel_estimate(pickup_lat, pickup_lng, hosp_lat, hosp_lng)


def fetch_route_geometry(
    pickup_lat: float,
    pickup_lng: float,
    hosp_lat: float,
    hosp_lng: float,
    *,
    osrm_base_url: str = "https://router.project-osrm.org",
    use_osrm: bool = True,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Fetch road polyline coordinates from OSRM; fall back to straight-line estimate."""
    fallback = straight_line_travel_estimate(pickup_lat, pickup_lng, hosp_lat, hosp_lng)
    fallback_coords = [[pickup_lat, pickup_lng], [hosp_lat, hosp_lng]]

    if not use_osrm or not osrm_base_url:
        return {**fallback, "coordinates": fallback_coords}

    url = (
        f"{osrm_base_url.rstrip('/')}/route/v1/driving/"
        f"{pickup_lng},{pickup_lat};{hosp_lng},{hosp_lat}"
    )
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url, params={"overview": "full", "geometries": "geojson"})
            if resp.status_code == 200:
                data = resp.json()
                routes = data.get("routes") or []
                if routes and routes[0].get("geometry", {}).get("coordinates"):
                    raw_coords = routes[0]["geometry"]["coordinates"]
                    # GeoJSON uses [lng, lat]; Leaflet expects [lat, lng]
                    latlngs = [[float(pt[1]), float(pt[0])] for pt in raw_coords]
                    minutes = max(1.0, round(float(routes[0]["duration"]) / 60.0, 1))
                    dist_km = round(float(routes[0].get("distance", 0.0)) / 1000.0, 2)
                    return {
                        "minutes": minutes,
                        "distance_km": dist_km,
                        "is_estimate": False,
                        "label": f"{int(round(minutes))} minutes away",
                        "coordinates": latlngs,
                    }
    except Exception:
        pass

    return {**fallback, "coordinates": fallback_coords}


def match_hospitals(
    case: dict[str, Any],
    hospitals: list[dict[str, Any]],
    *,
    osrm_base_url: str = "https://router.project-osrm.org",
    use_osrm: bool = True,
    excluded_hospital_ids: Optional[set[str]] = None,
    travel_fn: Optional[Callable[[float, float, float, float], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Filter qualifying hospitals, rank by travel time then capacity, and build check logs."""
    excluded = excluded_hospital_ids or set()
    severity = (case.get("final_severity") or case.get("calculated_severity") or "medium").lower()
    needs_icu = severity == "high"
    bed_field = "icu_beds_available" if needs_icu else "trauma_beds_available"
    bed_label = "ICU bed" if needs_icu else "trauma bed"

    needed_specialty = get_needed_specialty(case.get("injury_type", ""))
    needs_blood = bool(case.get("needs_blood"))
    patient_bg = case.get("blood_group") or "Unknown"
    compatible_groups = get_compatible_blood_groups(patient_bg)

    active_hospitals = [
        h for h in hospitals if h.get("is_active", True) and h["id"] not in excluded
    ]

    bed_ok_count = 0
    blood_ok_count = 0
    doc_ok_count = 0

    qualified: list[dict[str, Any]] = []
    disqualified: list[dict[str, Any]] = []

    for h in active_hospitals:
        reasons_failed: list[str] = []

        # 1. Bed check
        beds_free = int(h.get(bed_field) or 0)
        has_bed = beds_free >= 1
        if has_bed:
            bed_ok_count += 1
        else:
            reasons_failed.append(f"0 {bed_label}s free")

        # 2. Specialist check
        available_specialists = [
            d
            for d in (h.get("doctors") or [])
            if d.get("is_available") and d.get("specialty") == needed_specialty
        ]
        has_specialist = len(available_specialists) >= 1
        if has_specialist:
            doc_ok_count += 1
        else:
            reasons_failed.append(f"no {needed_specialty} available")

        # 3. Safe blood check (only if bleeding / needs_blood)
        chosen_blood_group: Optional[str] = None
        compatible_blood_total = 0
        if needs_blood:
            stock_map = {
                b["blood_group"]: int(b.get("units_available") or 0)
                for b in (h.get("blood_inventory") or [])
            }
            for bg in compatible_groups:
                units = stock_map.get(bg, 0)
                if units > 0:
                    compatible_blood_total += units
                    if chosen_blood_group is None:
                        chosen_blood_group = bg
            has_blood = compatible_blood_total >= 1
            if has_blood:
                blood_ok_count += 1
            else:
                reasons_failed.append(
                    f"no safe red cells for {patient_bg} (needs {', '.join(compatible_groups)})"
                )
        else:
            has_blood = True
            blood_ok_count += 1

        if reasons_failed:
            disqualified.append(
                {
                    "hospital_id": h["id"],
                    "hospital_name": h["name"],
                    "area": h.get("area", ""),
                    "reasons": reasons_failed,
                }
            )
            continue

        # 4. Travel time (OSRM or straight-line estimate fallback)
        if travel_fn is not None:
            travel = travel_fn(
                float(case["pickup_lat"]),
                float(case["pickup_lng"]),
                float(h["lat"]),
                float(h["lng"]),
            )
        else:
            travel = fetch_travel_time(
                float(case["pickup_lat"]),
                float(case["pickup_lng"]),
                float(h["lat"]),
                float(h["lng"]),
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
            )

        capacity_score = (
            int(h.get("icu_beds_available") or 0) * 3
            + int(h.get("ventilators_available") or 0)
            + int(h.get("trauma_beds_available") or 0)
            if needs_icu
            else int(h.get("trauma_beds_available") or 0) * 3
            + int(h.get("icu_beds_available") or 0)
        )

        reason_parts = [
            f"{'ICU' if needs_icu else 'Trauma bed'} free ({beds_free})",
            f"{needed_specialty.lower()} present",
        ]
        if needs_blood and chosen_blood_group:
            reason_parts.append(f"safe blood {chosen_blood_group} in stock")
        reason_parts.append(travel["label"])
        match_reason = ", ".join(reason_parts)

        qualified.append(
            {
                "hospital_id": h["id"],
                "hospital_name": h["name"],
                "area": h.get("area", ""),
                "phone": h.get("phone", ""),
                "travel_minutes": travel["minutes"],
                "distance_km": travel["distance_km"],
                "travel_is_estimate": travel["is_estimate"],
                "travel_label": travel["label"],
                "bed_type": "icu" if needs_icu else "trauma",
                "beds_available": beds_free,
                "needed_specialty": needed_specialty,
                "doctor_id": available_specialists[0]["id"],
                "doctor_name": available_specialists[0]["full_name"],
                "blood_group_matched": chosen_blood_group,
                "compatible_blood_total": compatible_blood_total,
                "capacity_score": capacity_score,
                "match_reason": match_reason,
            }
        )

    # 5. Rank qualifying hospitals: travel time FIRST (lowest minutes), then capacity (highest first)
    qualified.sort(
        key=lambda item: (
            round(float(item["travel_minutes"]), 1),
            -int(item["beds_available"]),
            -int(item["capacity_score"]),
            -int(item["compatible_blood_total"]),
            item["hospital_name"],
        )
    )

    total_checked = len(active_hospitals)

    # Build explicit structured checks for the Event Timeline (BED, BLOOD, DOCTOR, ROUTING)
    checks: list[dict[str, str]] = [
        {
            "step_name": "BED",
            "status": "ok" if bed_ok_count > 0 else "error",
            "message": (
                f"Bed check ({'ICU bed' if needs_icu else 'Trauma bed'} required for "
                f"{severity.upper()} priority): {bed_ok_count} of {total_checked} hospitals qualify."
            ),
        },
        {
            "step_name": "BLOOD",
            "status": (
                "info"
                if not needs_blood
                else ("ok" if blood_ok_count > 0 else "error")
            ),
            "message": (
                "Blood check: not required (no active bleeding recorded)."
                if not needs_blood
                else (
                    f"Blood check (patient {patient_bg}; safe red cells: {', '.join(compatible_groups)}): "
                    f"{blood_ok_count} of {total_checked} hospitals have compatible stock."
                )
            ),
        },
        {
            "step_name": "DOCTOR",
            "status": "ok" if doc_ok_count > 0 else "error",
            "message": (
                f"Doctor check ({needed_specialty} required for {case.get('injury_type')}): "
                f"{doc_ok_count} of {total_checked} hospitals have an available specialist."
            ),
        },
    ]

    if qualified:
        best = qualified[0]
        checks.append(
            {
                "step_name": "ROUTING",
                "status": "ok",
                "message": f"Selected {best['hospital_name']} — {best['match_reason']}.",
            }
        )
        return {
            "matched": True,
            "control_room_alert": False,
            "control_room_message": "",
            "recommended": best,
            "alternatives": qualified[1:],
            "disqualified": disqualified,
            "checks": checks,
        }

    # Loud control-room fallback when NO hospital qualifies
    warning_msg = (
        "NO QUALIFYING HOSPITAL FOUND — CALL EMERGENCY CONTROL ROOM IMMEDIATELY (108). "
        f"Checked {total_checked} hospitals for {severity.upper()} priority "
        f"({bed_label}, {needed_specialty}"
        + (f", safe blood for {patient_bg}" if needs_blood else "")
        + ")."
    )
    checks.append(
        {
            "step_name": "ROUTING",
            "status": "error",
            "message": warning_msg,
        }
    )
    return {
        "matched": False,
        "control_room_alert": True,
        "control_room_message": warning_msg,
        "recommended": None,
        "alternatives": [],
        "disqualified": disqualified,
        "checks": checks,
    }
