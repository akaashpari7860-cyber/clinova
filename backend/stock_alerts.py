"""Deterministic Low Blood & Medicine Stock Alert engine (Phase 15).

Computes alerts strictly from real inventory counts and thresholds — no AI
or made-up forecasts.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

LOW_BLOOD_THRESHOLD = 2


def compute_stock_alerts(
    hospitals: list[dict[str, Any]],
    blood_rows: list[dict[str, Any]],
    medicine_rows: list[dict[str, Any]],
    *,
    hospital_id: Optional[str] = None,
    blood_low_threshold: int = LOW_BLOOD_THRESHOLD,
) -> dict[str, Any]:
    """Return structured low blood & low medicine alerts sorted by urgency."""
    hosp_map = {h["id"]: h for h in hospitals if h.get("is_active", True)}
    if hospital_id:
        hosp_map = {hid: h for hid, h in hosp_map.items() if hid == hospital_id}

    blood_alerts: list[dict[str, Any]] = []
    for row in blood_rows:
        hid = row.get("hospital_id")
        if hid not in hosp_map:
            continue
        units = int(row.get("units_available") or 0)
        if units > blood_low_threshold:
            continue
        hosp = hosp_map[hid]
        level = "critical" if units == 0 else "warning"
        bg = row.get("blood_group", "")
        msg = (
            f"{hosp['name']}: {bg} blood is OUT OF STOCK (0 units)."
            if units == 0
            else f"{hosp['name']}: {bg} blood is LOW ({units} unit{'s' if units != 1 else ''}, alert at <= {blood_low_threshold})."
        )
        blood_alerts.append(
            {
                "item_type": "blood",
                "level": level,
                "hospital_id": hid,
                "hospital_name": hosp["name"],
                "area": hosp.get("area", ""),
                "item_name": f"Blood Group {bg}",
                "blood_group": bg,
                "units_available": units,
                "min_threshold": blood_low_threshold,
                "unit_label": "units",
                "updated_at": row.get("updated_at"),
                "message": msg,
            }
        )

    medicine_alerts: list[dict[str, Any]] = []
    for row in medicine_rows:
        hid = row.get("hospital_id")
        if hid not in hosp_map:
            continue
        units = int(row.get("units_available") or 0)
        threshold = int(row.get("min_threshold") or 0)
        if units > threshold:
            continue
        hosp = hosp_map[hid]
        level = "critical" if units == 0 else "warning"
        name = row.get("medicine_name", "Unknown Supply")
        unit_label = row.get("unit_label") or "units"
        msg = (
            f"{hosp['name']}: {name} is OUT OF STOCK (0 {unit_label})."
            if units == 0
            else f"{hosp['name']}: {name} is LOW ({units} {unit_label}, minimum {threshold})."
        )
        medicine_alerts.append(
            {
                "item_type": "medicine",
                "level": level,
                "hospital_id": hid,
                "hospital_name": hosp["name"],
                "area": hosp.get("area", ""),
                "item_name": name,
                "category": row.get("category", "Emergency"),
                "units_available": units,
                "min_threshold": threshold,
                "unit_label": unit_label,
                "updated_at": row.get("updated_at"),
                "message": msg,
            }
        )

    level_rank = {"critical": 0, "warning": 1}
    blood_alerts.sort(
        key=lambda a: (level_rank.get(a["level"], 9), a["units_available"], a["hospital_name"], a["item_name"])
    )
    medicine_alerts.sort(
        key=lambda a: (level_rank.get(a["level"], 9), a["units_available"], a["hospital_name"], a["item_name"])
    )
    all_alerts = sorted(
        blood_alerts + medicine_alerts,
        key=lambda a: (
            level_rank.get(a["level"], 9),
            0 if a["item_type"] == "blood" else 1,
            a["units_available"],
            a["hospital_name"],
            a["item_name"],
        ),
    )

    hospitals_affected = len({a["hospital_id"] for a in all_alerts})
    return {
        "summary": {
            "total_alerts": len(all_alerts),
            "critical_count": sum(1 for a in all_alerts if a["level"] == "critical"),
            "warning_count": sum(1 for a in all_alerts if a["level"] == "warning"),
            "low_blood_count": len(blood_alerts),
            "low_medicine_count": len(medicine_alerts),
            "hospitals_affected": hospitals_affected,
        },
        "thresholds": {
            "blood_low_at_or_below": blood_low_threshold,
            "blood_critical_at": 0,
        },
        "blood_alerts": blood_alerts,
        "medicine_alerts": medicine_alerts,
        "all_alerts": all_alerts,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
