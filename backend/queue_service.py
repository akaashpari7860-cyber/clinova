"""Deterministic Emergency Queue sorted by clinical priority (High -> Medium -> Low).

Prototype - fake data - not for real medical use.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

QUEUE_ACTIVE_STATUSES = {
    "created",
    "awaiting_hospital",
    "accepted",
    "en_route",
    "arrived",
    "manual_control_room",
}

PRIORITY_ORDER = {
    "high": 1,
    "medium": 2,
    "low": 3,
    "pending": 4,
}


def _parse_dt(iso_str: Optional[str]) -> datetime:
    if not iso_str:
        return datetime.now(timezone.utc)
    s = str(iso_str).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


def build_emergency_queue(
    cases: list[dict[str, Any]],
    hospitals: list[dict[str, Any]],
    *,
    hospital_id: Optional[str] = None,
    severity_filter: Optional[str] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Return active cases sorted strictly by priority (High -> Medium -> Low), NEWS2, then wait time."""
    ref_now = now or datetime.now(timezone.utc)
    hosp_map = {h["id"]: h["name"] for h in hospitals}

    active = [c for c in cases if c.get("status") in QUEUE_ACTIVE_STATUSES]
    if hospital_id:
        active = [c for c in active if c.get("assigned_hospital_id") == hospital_id]

    counts = {
        "total": len(active),
        "high": sum(1 for c in active if (c.get("final_severity") or "").lower() == "high"),
        "medium": sum(1 for c in active if (c.get("final_severity") or "").lower() == "medium"),
        "low": sum(1 for c in active if (c.get("final_severity") or "").lower() == "low"),
        "control_room": sum(1 for c in active if c.get("status") == "manual_control_room"),
    }

    if severity_filter and severity_filter.lower() in ("high", "medium", "low"):
        want = severity_filter.lower()
        active = [c for c in active if (c.get("final_severity") or "").lower() == want]

    def sort_key(c: dict[str, Any]) -> tuple:
        sev = (c.get("final_severity") or "pending").lower()
        prio = PRIORITY_ORDER.get(sev, 4)
        manual_first = 0 if c.get("manual_assessment_required") else 1
        score_desc = -(int(c["news2_score"]) if c.get("news2_score") is not None else -1)
        created_ts = _parse_dt(c.get("created_at")).timestamp()
        return (prio, manual_first, score_desc, created_ts, c.get("case_code") or "")

    active.sort(key=sort_key)

    queue_rows: list[dict[str, Any]] = []
    for idx, c in enumerate(active, start=1):
        created_dt = _parse_dt(c.get("created_at"))
        wait_min = max(0, int((ref_now - created_dt).total_seconds() // 60))
        hid = c.get("assigned_hospital_id")
        queue_rows.append(
            {
                "queue_position": idx,
                "id": c["id"],
                "case_code": c["case_code"],
                "patient_name": c["patient_name"],
                "age": c["age"],
                "sex": c["sex"],
                "injury_type": c["injury_type"],
                "blood_group": c["blood_group"],
                "needs_blood": bool(c.get("needs_blood")),
                "allergies": c.get("allergies", ""),
                "final_severity": (c.get("final_severity") or "pending").lower(),
                "news2_score": c.get("news2_score"),
                "manual_assessment_required": bool(c.get("manual_assessment_required")),
                "assigned_hospital_id": hid,
                "assigned_hospital_name": hosp_map.get(hid) if hid else None,
                "status": c["status"],
                "wait_minutes": wait_min,
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
            }
        )

    return {"counts": counts, "queue": queue_rows}
