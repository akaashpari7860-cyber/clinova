"""Shadow Mode — real-count ICU shortage warnings (no made-up time predictions).

Prototype - fake data - not for real medical use.
"""

from __future__ import annotations

from typing import Any

ACTIVE_INCOMING_STATUSES = {"awaiting_hospital", "accepted", "en_route"}


def compute_shadow_mode(
    hospitals: list[dict[str, Any]],
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute ICU shortage warnings strictly from real free-bed and incoming critical counts."""
    hospital_reports: list[dict[str, Any]] = []
    active_alerts: list[dict[str, Any]] = []

    for h in hospitals:
        if not h.get("is_active", True):
            continue
        hid = h["id"]
        icu_free = int(h.get("icu_beds_available") or 0)
        icu_total = int(h.get("icu_beds_total") or 0)

        incoming_critical = [
            c
            for c in cases
            if c.get("assigned_hospital_id") == hid
            and c.get("status") in ACTIVE_INCOMING_STATUSES
            and (c.get("final_severity") or "").lower() == "high"
        ]
        incoming_total = len(incoming_critical)
        incoming_unreserved = sum(
            1 for c in incoming_critical if c.get("status") == "awaiting_hospital"
        )

        if icu_free == 0:
            level = "exhausted"
            warning = True
            message = (
                f"ICU FULL at {h['name']}: 0 of {icu_total} ICU beds free "
                f"({incoming_total} incoming high-severity case(s))."
            )
        elif incoming_unreserved >= icu_free or incoming_total > icu_free:
            level = "shortage"
            warning = True
            message = (
                f"ICU SHORTAGE WARNING at {h['name']}: {icu_free} of {icu_total} ICU bed(s) free "
                f"with {incoming_total} incoming high-severity case(s) "
                f"({incoming_unreserved} awaiting bed)."
            )
        else:
            level = "normal"
            warning = False
            message = (
                f"{icu_free} of {icu_total} ICU bed(s) free; "
                f"{incoming_total} incoming high-severity case(s)."
            )

        entry = {
            "hospital_id": hid,
            "hospital_name": h["name"],
            "area": h.get("area", ""),
            "icu_beds_available": icu_free,
            "icu_beds_total": icu_total,
            "incoming_critical_cases": incoming_total,
            "incoming_unreserved_critical": incoming_unreserved,
            "warning": warning,
            "level": level,
            "message": message,
        }
        hospital_reports.append(entry)
        if warning:
            active_alerts.append(entry)

    # Show most severe warnings first (exhausted -> shortage -> normal)
    severity_order = {"exhausted": 0, "shortage": 1, "normal": 2}
    hospital_reports.sort(key=lambda x: (severity_order.get(x["level"], 9), x["icu_beds_available"], x["hospital_name"]))
    active_alerts.sort(key=lambda x: (severity_order.get(x["level"], 9), x["icu_beds_available"], x["hospital_name"]))

    return {
        "warnings_count": len(active_alerts),
        "alerts": active_alerts,
        "hospitals": hospital_reports,
    }
