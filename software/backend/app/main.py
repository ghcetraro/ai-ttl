"""API REST ai-ttl (reclamos + políticas)."""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from pydantic import BaseModel, Field

from . import claims, db

LOG_LEVEL = os.getenv("LOG_LEVEL", "info").lower()
_level = getattr(logging, LOG_LEVEL.upper(), None)
if _level is None:
    _level = logging.INFO
logging.basicConfig(level=_level)
log = logging.getLogger("ai-ttl-api")

API_TOKEN = os.getenv("API_TOKEN", "change-me-token")
APP_VERSION = os.getenv("APP_VERSION", "0.1.0")

ACTIVE_CLAIMS = Gauge("ai_ttl_active_claims", "Reclamos activos")
POLICIES_ENABLED = Gauge("ai_ttl_policies_enabled", "Políticas habilitadas")

app = FastAPI(title="ai-ttl-api", version=APP_VERSION)


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    try:
        with db.db() as conn:
            n = claims.purge_claim_history_by_retention(conn)
            if n:
                log.info("Historial de reclamos: %s filas purgadas por retención", n)
    except Exception:
        log.exception("purge historial al arranque")
    log.info("API ai-ttl lista")


def require_api_token(
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
) -> None:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_api_token:
        token = x_api_token.strip()
    if not token:
        raise HTTPException(status_code=401, detail="Token inválido")
    if token == API_TOKEN:
        return
    with db.db() as conn:
        if not db.token_exists(conn, token):
            raise HTTPException(status_code=401, detail="Token inválido")


class ClaimIn(BaseModel):
    scope_key: str = Field(min_length=1, max_length=512)
    scope_type: str = Field(default="path", pattern="^(path|slug|project)$")
    branch: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=255)
    owner_id: str = Field(min_length=1, max_length=128)
    owner_kind: str = Field(default="agent", max_length=32)
    owner_meta: dict[str, Any] | None = None
    ttl_seconds: int | None = Field(default=None, ge=60, le=86400)
    hub_job_id: str | None = Field(default=None, max_length=64)
    tablero_issue_id: int | None = None


class HeartbeatIn(BaseModel):
    ttl_seconds: int | None = Field(default=None, ge=60, le=86400)


class ClaimSettingsPatch(BaseModel):
    default_ttl_minutes: int = Field(ge=1, le=1440)


class ReleaseIn(BaseModel):
    status: str = Field(default="completed", pattern="^(completed|cancelled)$")


class PolicyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scope_type: str = Field(default="path", pattern="^(path|slug|project)$")
    scope_key: str = Field(min_length=1, max_length=512)
    scope_match: str = Field(default="prefix", pattern="^(exact|prefix|glob)$")
    policy_kind: str = Field(default="requirement", pattern="^(prohibition|requirement|reminder)$")
    severity: str = Field(default="warn", pattern="^(info|warn|block)$")
    body: str = Field(min_length=1, max_length=8000)
    enabled: bool = True
    valid_from: str | None = None
    valid_until: str | None = None


class PolicyPatch(BaseModel):
    name: str | None = None
    scope_type: str | None = None
    scope_key: str | None = None
    scope_match: str | None = None
    policy_kind: str | None = None
    severity: str | None = None
    body: str | None = None
    enabled: bool | None = None
    valid_from: str | None = None
    valid_until: str | None = None


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str = ""
    password: str | None = None
    role: str = "readonly"
    user_id: int | None = None


class OidcIn(BaseModel):
    email: str = ""
    name: str = ""
    sub: str = ""


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ImportIn(BaseModel):
    version: int = 1
    policies: list[dict[str, Any]] = Field(default_factory=list)
    replace: bool = True


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": APP_VERSION}


@app.get("/metrics")
def metrics() -> Response:
    try:
        with db.db() as conn:
            stats = claims.dashboard_stats(conn)
        ACTIVE_CLAIMS.set(stats["active_claims"])
        POLICIES_ENABLED.set(stats["active_policies"])
    except Exception:
        log.exception("metrics")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/dashboard", dependencies=[Depends(require_api_token)])
def api_dashboard() -> dict[str, Any]:
    with db.db() as conn:
        stats = claims.dashboard_stats(conn)
        active = claims.list_active(conn)[:50]
    return {**stats, "recent_claims": active}


@app.get("/api/v1/agent-work/active", dependencies=[Depends(require_api_token)])
def api_active(
    path: str | None = None,
    slug: str | None = None,
    project_id: str | None = None,
    scope_key: str | None = None,
    scope_type: str | None = None,
    include_children: bool = Query(default=False),
    q: str | None = None,
) -> dict[str, Any]:
    with db.db() as conn:
        rows = claims.list_active(
            conn,
            path=path,
            slug=slug,
            project_id=project_id,
            scope_key=scope_key,
            scope_type=scope_type,
            include_children=include_children,
            q=q,
        )
    return {"items": rows, "count": len(rows)}


@app.delete("/api/v1/agent-work/active", dependencies=[Depends(require_api_token)])
def api_delete_active_claims() -> dict[str, Any]:
    with db.db() as conn:
        deleted = claims.delete_all_active_claims(conn)
    return {"deleted": deleted}


@app.get("/api/v1/agent-work/history", dependencies=[Depends(require_api_token)])
def api_claim_history(
    q: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with db.db() as conn:
        rows = claims.list_claim_history(conn, q=q, limit=limit)
        retention = claims.history_retention_days()
    return {
        "items": rows,
        "count": len(rows),
        "retention_days": retention,
    }


@app.delete("/api/v1/agent-work/history", dependencies=[Depends(require_api_token)])
def api_delete_claim_history() -> dict[str, Any]:
    with db.db() as conn:
        deleted = claims.delete_all_claim_history(conn)
    return {"deleted": deleted}


@app.get("/api/v1/agent-work/settings", dependencies=[Depends(require_api_token)])
def api_get_claim_settings() -> dict[str, Any]:
    with db.db() as conn:
        seconds = claims.default_ttl_seconds(conn)
    return {
        "default_ttl_seconds": seconds,
        "default_ttl_minutes": max(1, seconds // 60),
    }


@app.patch("/api/v1/agent-work/settings", dependencies=[Depends(require_api_token)])
def api_patch_claim_settings(body: ClaimSettingsPatch) -> dict[str, Any]:
    seconds = body.default_ttl_minutes * 60
    with db.db() as conn:
        ttl = claims.set_default_ttl_seconds(conn, seconds)
    return {
        "default_ttl_seconds": ttl,
        "default_ttl_minutes": max(1, ttl // 60),
    }


@app.delete(
    "/api/v1/agent-work/claims/{claim_id}",
    dependencies=[Depends(require_api_token)],
)
def api_delete_claim(claim_id: str) -> dict[str, Any]:
    with db.db() as conn:
        ok = claims.delete_history_claim(conn, claim_id)
    if not ok:
        raise HTTPException(404, "Entrada no encontrada o reclamo aún activo")
    return {"deleted": True, "id": claim_id}


@app.get("/api/v1/agent-work/check", dependencies=[Depends(require_api_token)])
def api_check(
    path: str | None = None,
    slug: str | None = None,
    project_id: str | None = None,
    scope_key: str | None = None,
    scope_type: str | None = "path",
    owner_id: str | None = None,
    include_children: bool = Query(default=False),
) -> dict[str, Any]:
    key = scope_key or path or slug or project_id
    if not key:
        raise HTTPException(400, "Indicá path, slug, project_id o scope_key")
    st = scope_type or ("slug" if slug else "project" if project_id else "path")
    with db.db() as conn:
        return claims.check_conflict(
            conn,
            scope_key=key,
            scope_type=st,
            owner_id=owner_id,
            include_children=include_children,
        )


@app.post("/api/v1/agent-work/claims", dependencies=[Depends(require_api_token)])
def api_create_claim(body: ClaimIn) -> dict[str, Any]:
    try:
        with db.db() as conn:
            ttl = (
                body.ttl_seconds
                if body.ttl_seconds is not None
                else claims.default_ttl_seconds(conn)
            )
            return claims.create_claim(
                conn,
                scope_key=body.scope_key,
                scope_type=body.scope_type,
                branch=body.branch,
                title=body.title,
                owner_id=body.owner_id,
                owner_kind=body.owner_kind,
                owner_meta=body.owner_meta,
                ttl_seconds=ttl,
                hub_job_id=body.hub_job_id,
                tablero_issue_id=body.tablero_issue_id,
            )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post(
    "/api/v1/agent-work/claims/{claim_id}/heartbeat",
    dependencies=[Depends(require_api_token)],
)
def api_heartbeat(claim_id: str, body: HeartbeatIn | None = None) -> dict[str, Any]:
    try:
        with db.db() as conn:
            if body and body.ttl_seconds is not None:
                ttl = body.ttl_seconds
            else:
                ttl = claims.default_ttl_seconds(conn)
            return claims.heartbeat(conn, claim_id, ttl_seconds=ttl)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post(
    "/api/v1/agent-work/claims/{claim_id}/release",
    dependencies=[Depends(require_api_token)],
)
def api_release(claim_id: str, body: ReleaseIn | None = None) -> dict[str, Any]:
    status = body.status if body else "completed"
    try:
        with db.db() as conn:
            return claims.release_claim(conn, claim_id, status=status)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/v1/policies", dependencies=[Depends(require_api_token)])
def api_list_policies(q: str | None = None) -> dict[str, Any]:
    with db.db() as conn:
        rows = claims.list_policies(conn, q=q)
    return {"items": rows, "count": len(rows)}


@app.get("/api/v1/policies/{policy_id}", dependencies=[Depends(require_api_token)])
def api_get_policy(policy_id: int) -> dict[str, Any]:
    with db.db() as conn:
        row = claims.get_policy(conn, policy_id)
    if not row:
        raise HTTPException(404, "Política no encontrada")
    return row


@app.post("/api/v1/policies", dependencies=[Depends(require_api_token)])
def api_create_policy(body: PolicyIn) -> dict[str, Any]:
    try:
        with db.db() as conn:
            return claims.create_policy(conn, body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.patch("/api/v1/policies/{policy_id}", dependencies=[Depends(require_api_token)])
def api_patch_policy(policy_id: int, body: PolicyPatch) -> dict[str, Any]:
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    with db.db() as conn:
        row = claims.update_policy(conn, policy_id, data)
    if not row:
        raise HTTPException(404, "Política no encontrada")
    return row


@app.delete("/api/v1/policies/{policy_id}", dependencies=[Depends(require_api_token)])
def api_delete_policy(policy_id: int) -> dict[str, bool]:
    with db.db() as conn:
        ok = claims.delete_policy(conn, policy_id)
    if not ok:
        raise HTTPException(404, "Política no encontrada")
    return {"deleted": True}


@app.post("/api/auth/login", dependencies=[Depends(require_api_token)])
def api_login(body: LoginIn) -> dict[str, Any]:
    with db.db() as conn:
        user = db.authenticate(conn, body.username, body.password)
    if not user:
        raise HTTPException(401, "Credenciales inválidas")
    return user


@app.get("/api/users", dependencies=[Depends(require_api_token)])
def api_users() -> list[dict[str, Any]]:
    with db.db() as conn:
        return db.list_users(conn)


@app.post("/api/users", dependencies=[Depends(require_api_token)])
def api_user_upsert(body: UserIn) -> dict[str, Any]:
    try:
        with db.db() as conn:
            return db.upsert_local_user(
                conn, body.username, body.password, body.role, body.user_id
            )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/users/{user_id}", dependencies=[Depends(require_api_token)])
def api_user_delete(user_id: int) -> dict[str, bool]:
    with db.db() as conn:
        ok = db.delete_user(conn, user_id)
    if not ok:
        raise HTTPException(400, "No se pudo borrar el usuario")
    return {"deleted": True}


@app.post("/api/auth/oidc", dependencies=[Depends(require_api_token)])
def api_oidc(body: OidcIn) -> dict[str, Any]:
    with db.db() as conn:
        return db.ensure_oidc_user(conn, body.email, body.name, body.sub)


@app.get("/api/tokens", dependencies=[Depends(require_api_token)])
def api_tokens() -> list[dict[str, Any]]:
    with db.db() as conn:
        return db.list_tokens(conn)


@app.post("/api/tokens", dependencies=[Depends(require_api_token)])
def api_token_create(body: TokenIn) -> dict[str, Any]:
    try:
        with db.db() as conn:
            return db.create_token(conn, body.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/tokens/{token_id}", dependencies=[Depends(require_api_token)])
def api_token_delete(token_id: int) -> dict[str, bool]:
    with db.db() as conn:
        ok = db.delete_token(conn, token_id)
    if not ok:
        raise HTTPException(400, "No se pudo borrar el token")
    return {"deleted": True}


@app.get("/api/export", dependencies=[Depends(require_api_token)])
def api_export() -> dict[str, Any]:
    with db.db() as conn:
        return db.export_all(conn)


@app.post("/api/import", dependencies=[Depends(require_api_token)])
def api_import(body: ImportIn) -> dict[str, Any]:
    with db.db() as conn:
        return db.import_all(conn, body.model_dump(), replace=body.replace)


class UiStateIn(BaseModel):
    username: str
    theme: str = "dark"


class UiEventIn(BaseModel):
    username: str = ""
    kind: str
    summary: str


@app.get("/api/ui-state", dependencies=[Depends(require_api_token)])
def api_ui_state(username: str = "") -> dict[str, str]:
    with db.db() as conn:
        return {"theme": db.get_ui_theme(conn, username.strip()[:190])}


@app.post("/api/ui-state", dependencies=[Depends(require_api_token)])
def api_ui_state_set(body: UiStateIn) -> dict[str, str]:
    with db.db() as conn:
        return {"theme": db.set_ui_theme(conn, body.username.strip()[:190], body.theme)}


@app.get("/api/ui-events", dependencies=[Depends(require_api_token)])
def api_ui_events() -> dict[str, Any]:
    with db.db() as conn:
        return {"items": db.list_ui_events(conn)}


@app.post("/api/ui-events", dependencies=[Depends(require_api_token)])
def api_ui_events_add(body: UiEventIn) -> dict[str, bool]:
    with db.db() as conn:
        db.record_ui_event(conn, body.username, body.kind, body.summary)
    return {"ok": True}