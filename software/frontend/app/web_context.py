"""Contexto Jinja compartido."""
from __future__ import annotations

import os
from typing import Any

from fastapi import Request

APP_SLUG = os.getenv("APP_SLUG", "ai-ttl")
APP_NAME = os.getenv("APP_NAME", "AI TTL")
APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
OIDC_ENABLED = os.getenv("OIDC_ENABLED", "false").lower() == "true"
SERVICE_USER = os.getenv("SERVICE_USER", "admin")


def session_user(request: Request) -> dict[str, Any] | None:
    return request.session.get("user")


def base_context(request: Request, page: str = "", **extra: Any) -> dict[str, Any]:
    u = session_user(request) or {}
    flash = request.session.pop("flash", None)
    ctx = {
        "request": request,
        "app_slug": APP_SLUG,
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "service_user": SERVICE_USER,
        "page": page,
        "user": u or None,
        "user_name": u.get("name"),
        "user_email": u.get("email"),
        "user_sub": u.get("sub"),
        "user_role": u.get("role") or "usuario",
        "web_auth_required": OIDC_ENABLED,
        "oidc_enabled": OIDC_ENABLED,
        "local_enabled": True,
        "helm_token": os.getenv("API_TOKEN", ""),
        "can_write": True,
        "is_admin": (u.get("role") or "") == "admin",
        "api_tokens": [],
        "app_users": [],
        "error": None,
        "import_ok": False,
        "token_ok": False,
        "token_revoked": False,
        "user_ok": False,
        "user_updated": False,
        "user_deleted": False,
        "new_api_token": None,
        "new_api_token_name": None,
        "active_tab": "apariencia",
        "flash": flash,
        "retention_days": 7,
    }
    ctx.update(extra)
    return ctx