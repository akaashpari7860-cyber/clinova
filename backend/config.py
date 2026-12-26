"""Configuration loader for Clinova."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

PROTOTYPE_BANNER = "Prototype - fake data - not for real medical use"


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str
    gemini_api_key: str
    gemini_model: str
    osrm_base_url: str
    app_env: str
    port: int
    demo_mode: bool

    @property
    def supabase_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_anon_key
            and "YOUR-PROJECT-ID" not in self.supabase_url
            and "your-supabase" not in self.supabase_anon_key
        )

    @property
    def active_mode(self) -> str:
        if self.demo_mode:
            return "demo"
        if self.supabase_configured:
            return "supabase"
        return "unconfigured"


def load_settings() -> Settings:
    return Settings(
        supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        supabase_anon_key=os.getenv("SUPABASE_ANON_KEY", "").strip(),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        osrm_base_url=os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org")
        .strip()
        .rstrip("/"),
        app_env=os.getenv("APP_ENV", "development").strip(),
        port=int(os.getenv("PORT", "8000")),
        demo_mode=os.getenv("CLINOVA_DEMO_MODE", "false").strip().lower()
        in {"1", "true", "yes"},
    )
