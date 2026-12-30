"""Server-side authentication and role-based access control."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, Header, HTTPException, Request

from backend.storage import DataStore


@dataclass(frozen=True)
class AuthContext:
    user: dict[str, Any]
    token: str


def get_store(request: Request) -> DataStore:
    store: DataStore | None = getattr(request.app.state, "store", None)
    if store is None:
        raise HTTPException(
            503,
            "Clinova is not connected to Supabase yet. Copy .env.example to .env and add your Supabase keys.",
        )
    return store


def get_auth_context(
    authorization: str | None = Header(default=None),
    store: DataStore = Depends(get_store),
) -> AuthContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Please log in first (missing access token).")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(401, "Please log in first (empty access token).")
    user = store.get_user_from_token(token)
    return AuthContext(user=user, token=token)


def require_roles(*allowed_roles: str) -> Callable[..., AuthContext]:
    def checker(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if ctx.user.get("role") not in allowed_roles:
            raise HTTPException(
                403,
                f"Access denied. This action requires role: {', '.join(allowed_roles)}.",
            )
        return ctx

    return checker


def ensure_hospital_scope(ctx: AuthContext, hospital_id: str) -> None:
    """Hospital admins can only edit their own hospital; super admins can edit any."""
    role = ctx.user.get("role")
    if role == "super_admin":
        return
    if role == "hospital_admin" and ctx.user.get("hospital_id") == hospital_id:
        return
    raise HTTPException(
        403, "You can only update resources for your own assigned hospital."
    )


def ensure_hospital_staff_scope(ctx: AuthContext, hospital_id: str) -> None:
    """Doctors and hospital admins can only act on their own hospital; super admins on any."""
    role = ctx.user.get("role")
    if role == "super_admin":
        return
    if role in ("hospital_admin", "doctor") and ctx.user.get("hospital_id") == hospital_id:
        return
    raise HTTPException(
        403, "You can only update beds or care records for your own assigned hospital."
    )
