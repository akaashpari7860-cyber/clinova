"""Mass Accident Mode — spreads 20 fake patients across hospitals, most serious first.

Prototype - fake data - not for real medical use.
"""

from __future__ import annotations

import copy
from typing import Any

from backend.matching import match_hospitals
from backend.news2 import SEVERITY_RANK, calculate_news2

# 20 realistic fake accident victims (varied injuries, ages, blood groups, vitals)
_FAKE_TEMPLATES: list[dict[str, Any]] = [
    {"name": "MC-01 Rajesh (Fake)", "age": 36, "sex": "male", "injury": "Road Traffic Accident", "bleed": True, "bg": "O+", "allergies": "Penicillin", "rr": 28, "spo2": 89, "o2": True, "bp": 84, "hr": 136, "cons": "voice", "temp": 36.2},
    {"name": "MC-02 Kavya (Fake)", "age": 24, "sex": "female", "injury": "Head / Brain Injury", "bleed": True, "bg": "A+", "allergies": "None", "rr": 26, "spo2": 91, "o2": True, "bp": 88, "hr": 132, "cons": "pain", "temp": 36.5},
    {"name": "MC-03 Vignesh (Fake)", "age": 45, "sex": "male", "injury": "Severe Bleeding / Stab Wound", "bleed": True, "bg": "Unknown", "allergies": "Sulfa", "rr": 27, "spo2": 90, "o2": True, "bp": 82, "hr": 138, "cons": "confusion", "temp": 35.4},
    {"name": "MC-04 Deepika (Fake)", "age": 29, "sex": "female", "injury": "Severe Burns", "bleed": False, "bg": "B+", "allergies": "None", "rr": 25, "spo2": 91, "o2": True, "bp": 92, "hr": 128, "cons": "alert", "temp": 37.8},
    {"name": "MC-05 Arjun (Fake)", "age": 12, "sex": "male", "injury": "Road Traffic Accident", "bleed": True, "bg": "O-", "allergies": "None", "rr": 22, "spo2": 95, "o2": False, "bp": 102, "hr": 110, "cons": "alert", "temp": 36.8},  # age < 16 -> manual assessment + HIGH
    {"name": "MC-06 Priya (Fake)", "age": 27, "sex": "female", "is_pregnant": True, "injury": "Road Traffic Accident", "bleed": False, "bg": "A+", "allergies": "None", "rr": 20, "spo2": 97, "o2": False, "bp": 112, "hr": 96, "cons": "alert", "temp": 36.9},  # pregnant -> manual assessment + HIGH
    {"name": "MC-07 Senthil (Fake)", "age": 54, "sex": "male", "injury": "Chest Pain / Cardiac", "bleed": False, "bg": "B+", "allergies": "Aspirin", "rr": 25, "spo2": 91, "o2": True, "bp": 88, "hr": 134, "cons": "alert", "temp": 36.6},
    {"name": "MC-08 Ananya (Fake)", "age": 31, "sex": "female", "injury": "Road Traffic Accident", "bleed": True, "bg": "AB+", "allergies": "None", "rr": 26, "spo2": 90, "o2": True, "bp": 90, "hr": 131, "cons": "alert", "temp": 36.7},
    {"name": "MC-09 Manoj (Fake)", "age": 42, "sex": "male", "injury": "Head / Brain Injury", "bleed": False, "bg": "O+", "allergies": "None", "rr": 24, "spo2": 92, "o2": True, "bp": 96, "hr": 118, "cons": "confusion", "temp": 36.8},
    {"name": "MC-10 Shanthi (Fake)", "age": 61, "sex": "female", "injury": "Chest Pain / Cardiac", "bleed": False, "bg": "A-", "allergies": "None", "rr": 23, "spo2": 93, "o2": True, "bp": 98, "hr": 116, "cons": "alert", "temp": 36.5},
    {"name": "MC-11 Prakash (Fake)", "age": 38, "sex": "male", "injury": "Fracture / Orthopedic Trauma", "bleed": True, "bg": "B+", "allergies": "None", "rr": 22, "spo2": 94, "o2": True, "bp": 102, "hr": 112, "cons": "alert", "temp": 36.9},
    {"name": "MC-12 Divya (Fake)", "age": 26, "sex": "female", "injury": "Road Traffic Accident", "bleed": False, "bg": "O+", "allergies": "Latex", "rr": 22, "spo2": 94, "o2": True, "bp": 105, "hr": 108, "cons": "alert", "temp": 37.0},
    {"name": "MC-13 Kumar (Fake)", "age": 49, "sex": "male", "injury": "Breathing Difficulty / Respiratory", "bleed": False, "bg": "A+", "allergies": "None", "rr": 24, "spo2": 93, "o2": True, "bp": 118, "hr": 102, "cons": "alert", "temp": 37.3},
    {"name": "MC-14 Nisha (Fake)", "age": 33, "sex": "female", "injury": "Road Traffic Accident", "bleed": True, "bg": "O+", "allergies": "None", "rr": 21, "spo2": 94, "o2": True, "bp": 108, "hr": 104, "cons": "alert", "temp": 36.8},
    {"name": "MC-15 Balaji (Fake)", "age": 40, "sex": "male", "injury": "General Emergency", "bleed": False, "bg": "B+", "allergies": "None", "rr": 21, "spo2": 95, "o2": False, "bp": 114, "hr": 106, "cons": "alert", "temp": 38.4},
    {"name": "MC-16 Meera (Fake)", "age": 22, "sex": "female", "injury": "General Emergency", "bleed": False, "bg": "A+", "allergies": "None", "rr": 18, "spo2": 98, "o2": False, "bp": 118, "hr": 86, "cons": "alert", "temp": 36.8},
    {"name": "MC-17 Deepak (Fake)", "age": 35, "sex": "male", "injury": "Road Traffic Accident", "bleed": False, "bg": "O+", "allergies": "None", "rr": 18, "spo2": 97, "o2": False, "bp": 122, "hr": 88, "cons": "alert", "temp": 36.9},
    {"name": "MC-18 Lakshmi (Fake)", "age": 50, "sex": "female", "injury": "General Emergency", "bleed": False, "bg": "B+", "allergies": "None", "rr": 16, "spo2": 98, "o2": False, "bp": 124, "hr": 78, "cons": "alert", "temp": 36.7},
    {"name": "MC-19 Harish (Fake)", "age": 28, "sex": "male", "injury": "Fracture / Orthopedic Trauma", "bleed": False, "bg": "AB+", "allergies": "None", "rr": 18, "spo2": 98, "o2": False, "bp": 120, "hr": 84, "cons": "alert", "temp": 36.8},
    {"name": "MC-20 Swathi (Fake)", "age": 30, "sex": "female", "injury": "General Emergency", "bleed": False, "bg": "O+", "allergies": "None", "rr": 17, "spo2": 99, "o2": False, "bp": 116, "hr": 76, "cons": "alert", "temp": 36.9},
]


def build_mass_accident_plan(
    *,
    incident_name: str,
    lat: float,
    lng: float,
    hospitals: list[dict[str, Any]],
    patient_count: int = 20,
    osrm_base_url: str = "https://router.project-osrm.org",
    use_osrm: bool = False,
) -> list[dict[str, Any]]:
    """Build 20 fake patients, score with NEWS2, sort most serious first, and spread across hospitals."""
    count = max(1, min(int(patient_count), 30))

    # 1. Generate fake patient payloads + deterministic NEWS2 triage
    staged: list[dict[str, Any]] = []
    for i in range(count):
        tpl = _FAKE_TEMPLATES[i % len(_FAKE_TEMPLATES)]
        # Slight realistic scatter around incident point (~100-400 m) so pins are clickable on map
        lat_offset = ((i % 5) - 2) * 0.0012
        lng_offset = ((i // 5) - 2) * 0.0012
        payload = {
            "patient_name": tpl["name"] if i < len(_FAKE_TEMPLATES) else f"MC-{i+1:02d} Fake Victim",
            "age": tpl["age"],
            "sex": tpl["sex"],
            "is_pregnant": bool(tpl.get("is_pregnant", False)),
            "injury_type": tpl["injury"],
            "injury_notes": f"Mass Accident Mode ({incident_name}) — fake simulation patient.",
            "needs_blood": bool(tpl["bleed"]),
            "blood_group": tpl["bg"],
            "allergies": tpl["allergies"],
            "pickup_address": incident_name,
            "pickup_lat": round(lat + lat_offset, 5),
            "pickup_lng": round(lng + lng_offset, 5),
            "respiratory_rate": tpl["rr"],
            "spo2": tpl["spo2"],
            "on_oxygen": tpl["o2"],
            "systolic_bp": tpl["bp"],
            "heart_rate": tpl["hr"],
            "consciousness": tpl["cons"],
            "temperature_c": tpl["temp"],
        }
        triage = calculate_news2(
            age=payload["age"],
            is_pregnant=payload["is_pregnant"],
            respiratory_rate=payload["respiratory_rate"],
            spo2=payload["spo2"],
            on_oxygen=payload["on_oxygen"],
            systolic_bp=payload["systolic_bp"],
            heart_rate=payload["heart_rate"],
            consciousness=payload["consciousness"],
            temperature_c=payload["temperature_c"],
        )
        staged.append({"order_seed": i, "payload": payload, "triage": triage})

    # 2. Sort MOST SERIOUS FIRST: High -> Medium -> Low, then manual assessment / higher NEWS2 score first
    staged.sort(
        key=lambda item: (
            -SEVERITY_RANK.get(item["triage"]["calculated_severity"], 1),
            0 if item["triage"]["manual_assessment_required"] else 1,
            -(item["triage"]["news2_score"] if item["triage"]["news2_score"] is not None else 99),
            item["order_seed"],
        )
    )

    # 3. Spread across hospitals using virtual capacity tracking so hospitals don't overload blindly
    virtual_hospitals = copy.deepcopy(hospitals)
    hosp_by_id = {h["id"]: h for h in virtual_hospitals}

    planned: list[dict[str, Any]] = []
    for priority_rank, item in enumerate(staged, start=1):
        case_like = {
            **item["payload"],
            "calculated_severity": item["triage"]["calculated_severity"],
            "final_severity": item["triage"]["calculated_severity"],
            "news2_score": item["triage"]["news2_score"],
            "manual_assessment_required": item["triage"]["manual_assessment_required"],
        }
        match = match_hospitals(
            case_like,
            virtual_hospitals,
            osrm_base_url=osrm_base_url,
            use_osrm=use_osrm,
        )

        # Decrement virtual bed (and blood if bleeding) so next patients spread cleanly across hospitals
        if match["matched"] and match["recommended"]:
            rec = match["recommended"]
            vh = hosp_by_id[rec["hospital_id"]]
            if rec["bed_type"] == "icu":
                vh["icu_beds_available"] = max(0, int(vh["icu_beds_available"]) - 1)
            else:
                vh["trauma_beds_available"] = max(0, int(vh["trauma_beds_available"]) - 1)
            if case_like["needs_blood"] and rec.get("blood_group_matched"):
                for b in vh.get("blood_inventory") or []:
                    if b["blood_group"] == rec["blood_group_matched"] and int(b["units_available"]) > 0:
                        b["units_available"] = int(b["units_available"]) - 1
                        break

        planned.append(
            {
                "priority_order": priority_rank,
                "payload": item["payload"],
                "triage": item["triage"],
                "match": match,
            }
        )
    return planned
