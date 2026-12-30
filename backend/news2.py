"""Deterministic NEWS2 severity scoring in pure Python (never AI).

Prototype - fake data - not for real medical use.

Rules implemented exactly:
- Valid for age >= 16 and NOT pregnant only; otherwise flag
  "needs manual assessment" and treat as High.
- Breathing rate: <=8:3, 9-11:1, 12-20:0, 21-24:2, >=25:3
- SpO2 (Scale 1): <=91:3, 92-93:2, 94-95:1, >=96:0
- On oxygen: True:2, False:0
- Systolic BP: <=90:3, 91-100:2, 101-110:1, 111-219:0, >=220:3
- Heart rate: <=40:3, 41-50:1, 51-90:0, 91-110:1, 111-130:2, >=131:3
- Consciousness: alert:0; confusion / voice / pain / unresponsive:3
- Temperature C: <=35.0:3, 35.1-36.0:1, 36.1-38.0:0, 38.1-39.0:1, >=39.1:2
- Total: 0-4 Low, 5-6 Medium, 7+ High.
- Any single parameter scoring 3 means at least Medium.
- Missing vitals = no "Low" result (at least Medium).
- Staff can raise severity, never lower it.
"""

from __future__ import annotations

from typing import Any, Optional

SEVERITY_RANK: dict[str, int] = {
    "low": 1,
    "medium": 2,
    "high": 3,
}

VITAL_LABELS: dict[str, str] = {
    "respiratory_rate": "Breathing rate",
    "spo2": "SpO2",
    "on_oxygen": "Oxygen support",
    "systolic_bp": "Systolic BP",
    "heart_rate": "Heart rate",
    "consciousness": "Consciousness",
    "temperature_c": "Temperature (°C)",
}


def score_respiratory_rate(val: int) -> int:
    if val <= 8:
        return 3
    if val <= 11:
        return 1
    if val <= 20:
        return 0
    if val <= 24:
        return 2
    return 3


def score_spo2(val: int) -> int:
    if val <= 91:
        return 3
    if val <= 93:
        return 2
    if val <= 95:
        return 1
    return 0


def score_on_oxygen(on_oxygen: bool) -> int:
    return 2 if on_oxygen else 0


def score_systolic_bp(val: int) -> int:
    if val <= 90:
        return 3
    if val <= 100:
        return 2
    if val <= 110:
        return 1
    if val <= 219:
        return 0
    return 3


def score_heart_rate(val: int) -> int:
    if val <= 40:
        return 3
    if val <= 50:
        return 1
    if val <= 90:
        return 0
    if val <= 110:
        return 1
    if val <= 130:
        return 2
    return 3


def score_consciousness(level: str) -> int:
    if level == "alert":
        return 0
    return 3


def score_temperature_c(temp_c: float) -> int:
    # Convert to integer tenths to avoid floating-point boundary drift (e.g. 35.1, 39.1)
    tenths = int(round(float(temp_c) * 10))
    if tenths <= 350:
        return 3
    if tenths <= 360:
        return 1
    if tenths <= 380:
        return 0
    if tenths <= 390:
        return 1
    return 2


def calculate_news2(
    *,
    age: int,
    is_pregnant: bool = False,
    respiratory_rate: Optional[int] = None,
    spo2: Optional[int] = None,
    on_oxygen: Optional[bool] = None,
    systolic_bp: Optional[int] = None,
    heart_rate: Optional[int] = None,
    consciousness: Optional[str] = None,
    temperature_c: Optional[float] = None,
) -> dict[str, Any]:
    """Return full deterministic NEWS2 triage result."""

    # 1. Age 16+ and not pregnant rule
    if age < 16 or is_pregnant:
        reasons = []
        if age < 16:
            reasons.append(f"patient age is {age} (< 16)")
        if is_pregnant:
            reasons.append("patient is pregnant")
        why = " and ".join(reasons)
        return {
            "eligible": False,
            "manual_assessment_required": True,
            "news2_score": None,
            "calculated_severity": "high",
            "has_single_three": False,
            "missing_vitals": [],
            "breakdown": {},
            "summary": (
                f"Needs manual assessment ({why}; NEWS2 applies only to non-pregnant patients aged 16+). "
                "Treated as HIGH priority."
            ),
        }

    # 2. Score each provided vital
    breakdown: dict[str, Optional[int]] = {}
    missing: list[str] = []

    scorers = [
        ("respiratory_rate", respiratory_rate, score_respiratory_rate),
        ("spo2", spo2, score_spo2),
        ("on_oxygen", on_oxygen, score_on_oxygen),
        ("systolic_bp", systolic_bp, score_systolic_bp),
        ("heart_rate", heart_rate, score_heart_rate),
        ("consciousness", consciousness, score_consciousness),
        ("temperature_c", temperature_c, score_temperature_c),
    ]

    for key, val, fn in scorers:
        if val is None:
            breakdown[key] = None
            missing.append(key)
        else:
            breakdown[key] = fn(val)

    recorded_points = [pts for pts in breakdown.values() if pts is not None]

    # All vitals missing -> cannot score, never Low, flag manual assessment
    if not recorded_points:
        return {
            "eligible": True,
            "manual_assessment_required": True,
            "news2_score": None,
            "calculated_severity": "medium",
            "has_single_three": False,
            "missing_vitals": missing,
            "breakdown": breakdown,
            "summary": (
                "All vitals are missing — cannot assign Low severity. "
                "Set to MEDIUM priority; needs manual assessment."
            ),
        }

    total_score = sum(recorded_points)
    has_single_three = any(pts == 3 for pts in recorded_points)

    # 3. Determine base severity from total
    if total_score >= 7:
        severity = "high"
    elif total_score >= 5:
        severity = "medium"
    else:
        severity = "low"

    notes: list[str] = [f"NEWS2 score {total_score}"]

    # 4. Any single 3 means at least Medium
    if has_single_three and severity == "low":
        severity = "medium"
        notes.append("raised to MEDIUM because at least one vital scored 3")

    # 5. Missing vitals = no "Low" result
    if missing and severity == "low":
        severity = "medium"
        missing_names = ", ".join(VITAL_LABELS[k] for k in missing)
        notes.append(f"cannot be LOW with missing vitals ({missing_names}) — set to MEDIUM")
    elif missing:
        missing_names = ", ".join(VITAL_LABELS[k] for k in missing)
        notes.append(f"missing vitals: {missing_names}")

    return {
        "eligible": True,
        "manual_assessment_required": False,
        "news2_score": total_score,
        "calculated_severity": severity,
        "has_single_three": has_single_three,
        "missing_vitals": missing,
        "breakdown": breakdown,
        "summary": "; ".join(notes) + f" → {severity.upper()} priority.",
    }


def can_raise_severity(current_severity: str, calculated_severity: str, new_severity: str) -> tuple[bool, str]:
    """Staff can raise severity, never lower it."""
    if new_severity not in SEVERITY_RANK:
        return False, "Severity must be one of: low, medium, high."
    cur_rank = SEVERITY_RANK.get(current_severity, 1)
    calc_rank = SEVERITY_RANK.get(calculated_severity, 1)
    new_rank = SEVERITY_RANK[new_severity]
    floor_rank = max(cur_rank, calc_rank)
    if new_rank < floor_rank:
        return False, "Staff can only raise severity, never lower it."
    if new_rank == floor_rank:
        return False, f"Case is already at {current_severity.upper()} severity."
    return True, ""
