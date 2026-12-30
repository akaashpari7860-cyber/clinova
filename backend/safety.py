"""Safety utilities for Clinova (Phase 16): rate limiting and manual fallback guidance.

Prototype - fake data - not for real medical use.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any


MANUAL_FALLBACK_INFO: dict[str, Any] = {
    "prototype_warning": "Prototype - fake data - not for real medical use",
    "emergency_control_room": "108 (Tamil Nadu / India Emergency Ambulance Control Room — Demo Reference)",
    "steps": [
        "If the website, AI draft, map, or travel-time service fails, switch immediately to voice radio or phone.",
        "Call the Emergency Control Room (108) or the receiving hospital ER desk directly.",
        "Share verbally: age, sex, injury, bleeding status, blood group, known allergies, and measured vitals (or NEWS2 score).",
        "Confirm bed availability, compatible red blood cells (O- if blood group is unknown), and on-duty specialist by voice before transfer.",
        "Record handover notes on paper until the system is reachable again.",
    ],
    "demo_chennai_er_desks": [
        {"hospital": "Guindy Trauma Care Center (Demo)", "phone": "044-0000-1001"},
        {"hospital": "Adyar Metro Emergency Hospital (Demo)", "phone": "044-0000-1002"},
        {"hospital": "Anna Nagar Acute Care Hospital (Demo)", "phone": "044-0000-1003"},
        {"hospital": "Velachery City Trauma Institute (Demo)", "phone": "044-0000-1004"},
        {"hospital": "T. Nagar General & Cardiac Center (Demo)", "phone": "044-0000-1005"},
    ],
}


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter per client IP + bucket."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = max(1, int(window_seconds))
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def check(self, client_key: str, bucket: str, limit: int) -> tuple[bool, int]:
        """Record a request if under limit. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        key = (client_key, bucket)
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(self.window_seconds - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
