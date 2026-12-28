"""Frontend web ai-ttl."""
from __future__ import annotations

import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .web_context import APP_NAME, APP_SLUG, APP_VERSION, OIDC_ENABLED, base_context, session_user

LOG_LEVEL = os.getenv("LOG_LEVEL", "info").lower()
_level = getattr(logging, LOG_LEVEL.upper(), None) or logging.INFO
logging.basicConfig(level=_level)
log = logging.getLogger("ai-ttl-web")

BACKEND_URL = os.getenv("BACKEND_URL", "http://ai-ttl-api:8000").rstrip("/")
API_TOKEN = os.getenv("API_TOKEN", "change-me-token")
SESSION_SECRET = os.getenv("SESSION_SECRET", "change-me-session")
SECURE_COOKIES = os.getenv("SECURE_COOKIES", "false").lower() == "true"
OIDC_ISSUER = os.getenv("OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "ai-ttl")
OIDC_CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET", "")
OIDC_REDIRECT_URI = os.getenv("OIDC_REDIRECT_URI", "")
OIDC_SCOPES = os.getenv("OIDC_SCOPES", "openid email profile")

ROOT = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(ROOT / "templates"))

app = FastAPI(title="ai-ttl-web", version=APP_VERSION)
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=SECURE_COOKIES,
)
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")


async def api(method: str, path: str, **kwargs: Any) -> Any:
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {API_TOKEN}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.request(method, f"{BACKEND_URL}{path}", headers=headers, **kwargs)
        if r.status_code >= 400:
            detail = r.text
            try:
                detail = r.json().get("detail", detail)
            except Exception:
                pass
            raise httpx.HTTPStatusError(str(detail), request=r.request, response=r)
        if r.status_code == 204 or not r.content:
            return None
        return r.json()


def require_login(request: Request) -> RedirectResponse | None:
    if not session_user(request):
        return RedirectResponse("/login", status_code=302)
    return None


def flash(request: Request, message: str, level: str = "ok") -> None:
    request.session["flash"] = {"message": message, "level": level}


async def template_ctx(request: Request, page: str = "", **extra: Any) -> dict[str, Any]:
    return base_context(request, page=page, **extra)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": APP_VERSION}


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if session_user(request):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        base_context(
            request,
            page="login",
            oidc_enabled=OIDC_ENABLED,
            app_tagline="Coordinación de agentes",
            error=request.query_params.get("error") == "1",
        ),
    )


@app.post("/login")
async def login_post(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        user = await api("POST", "/api/auth/login", json={"username": username, "password": password})
    except Exception:
        return RedirectResponse("/login?error=1", status_code=303)
    request.session["user"] = {
        "id": user["id"],
        "name": user["username"],
        "email": user.get("email") or "",
        "sub": "",
        "role": user.get("role") or "admin",
        "auth_type": "local",
    }
    await _note_event(request, "login", "Ingreso local")
    return RedirectResponse("/", status_code=303)


@app.get("/auth/oidc/login")
async def oidc_login(request: Request):
    if not OIDC_ENABLED:
        return RedirectResponse("/", status_code=302)
    state = secrets.token_urlsafe(24)
    request.session["oidc_state"] = state
    redirect = OIDC_REDIRECT_URI or str(request.url_for("oidc_callback"))
    async with httpx.AsyncClient(timeout=20.0) as client:
        conf = (await client.get(f"{OIDC_ISSUER}/.well-known/openid-configuration")).json()
    params = urlencode(
        {
            "client_id": OIDC_CLIENT_ID,
            "response_type": "code",
            "scope": OIDC_SCOPES,
            "redirect_uri": redirect,
            "state": state,
        }
    )
    return RedirectResponse(f"{conf['authorization_endpoint']}?{params}", status_code=302)


@app.get("/oidc/callback", name="oidc_callback")
async def oidc_callback(request: Request, code: str = "", state: str = ""):
    from fastapi import HTTPException

    if not OIDC_ENABLED:
        raise HTTPException(404, "OIDC deshabilitado")
    if not code or state != request.session.get("oidc_state"):
        flash(request, "Estado OIDC inválido", "error")
        return RedirectResponse("/login", status_code=302)
    redirect = OIDC_REDIRECT_URI or str(request.url_for("oidc_callback"))
    async with httpx.AsyncClient(timeout=20.0) as client:
        conf = (await client.get(f"{OIDC_ISSUER}/.well-known/openid-configuration")).json()
        token_r = await client.post(
            conf["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect,
                "client_id": OIDC_CLIENT_ID,
                "client_secret": OIDC_CLIENT_SECRET,
            },
        )
        token_r.raise_for_status()
        tokens = token_r.json()
        userinfo = (
            await client.get(
                conf["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
        ).json()
    email = userinfo.get("email") or ""
    name = userinfo.get("name") or userinfo.get("preferred_username") or email or "usuario"
    sub = userinfo.get("sub") or ""
    try:
        local = await api("POST", "/api/auth/oidc", json={"email": email, "name": name, "sub": sub})
        role = local.get("role") or "readonly"
        user_id = local.get("id")
    except Exception:
        log.exception("oidc provision")
        role = "readonly"
        user_id = None
    request.session["user"] = {
        "id": user_id,
        "name": name,
        "email": email,
        "sub": sub,
        "role": role,
        "auth_type": "oidc",
    }
    request.session.pop("oidc_state", None)
    await _note_event(request, "login", "Ingreso OIDC")
    return RedirectResponse("/", status_code=302)


def _actor(request: Request) -> str:
    u = session_user(request) or {}
    return str(u.get("sub") or u.get("name") or "")[:190]


async def _note_event(request: Request, kind: str, summary: str) -> None:
    actor = _actor(request)
    if not actor:
        return
    try:
        await api("POST", "/api/ui-events", json={"username": actor, "kind": kind, "summary": summary})
    except Exception as exc:
        log.warning("actividad: %s", exc)


@app.get("/tema")
async def tema_get(request: Request) -> JSONResponse:
    actor = _actor(request)
    if not actor:
        return JSONResponse({"theme": ""})
    try:
        data = await api("GET", "/api/ui-state", params={"username": actor})
    except Exception as exc:
        log.warning("tema: %s", exc)
        return JSONResponse({"theme": ""})
    theme = str((data or {}).get("theme") or "")
    return JSONResponse({"theme": theme if theme in {"light", "dark"} else ""})


@app.post("/tema")
async def tema_post(request: Request, theme: str = Form("dark")) -> JSONResponse:
    actor = _actor(request)
    if not actor:
        return JSONResponse({"ok": False}, status_code=401)
    value = "light" if theme == "light" else "dark"
    try:
        await api("POST", "/api/ui-state", json={"username": actor, "theme": value})
        await _note_event(request, "tema", "Tema claro" if value == "light" else "Tema oscuro")
    except Exception as exc:
        log.warning("tema: %s", exc)
        return JSONResponse({"ok": False}, status_code=502)
    return JSONResponse({"theme": value})


@app.get("/actividad", response_class=HTMLResponse)
async def actividad(request: Request):
    if redir := require_login(request):
        return redir
    events = []
    try:
        payload = await api("GET", "/api/ui-events")
        events = list((payload or {}).get("items") or [])
    except Exception as exc:
        log.warning("actividad: %s", exc)
    return templates.TemplateResponse(
        "actividad.html",
        base_context(request, page="actividad", events=events),
    )


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    if redir := require_login(request):
        return redir
    try:
        stats = await api("GET", "/api/dashboard")
    except Exception as exc:
        log.exception("dashboard")
        stats = {"active_claims": 0, "active_policies": 0, "recent_claims": []}
        flash(request, f"Error al cargar: {exc}", "error")
    return templates.TemplateResponse(
        "index.html",
        await template_ctx(request, page="dashboard", stats=stats),
    )


@app.get("/bloqueados")
async def bloqueados_redirect(request: Request):
    tab = request.query_params.get("tab") or "actuales"
    q = request.query_params.get("q") or ""
    url = f"/reclamos?tab={tab}"
    if q:
        url += f"&q={q}"
    return RedirectResponse(url, status_code=302)


@app.get("/historial")
async def historial_redirect(request: Request):
    q = request.query_params.get("q") or ""
    url = "/reclamos?tab=historial"
    if q:
        url += f"&q={q}"
    return RedirectResponse(url, status_code=302)


@app.get("/reclamos", response_class=HTMLResponse)
async def reclamos_page(request: Request):
    if redir := require_login(request):
        return redir
    tab = request.query_params.get("tab") or "actuales"
    if tab not in {"actuales", "historial", "configuracion"}:
        tab = "actuales"
    q = request.query_params.get("q") or ""
    q_actuales = request.query_params.get("q_actuales")
    if q_actuales is None:
        q_actuales = q if tab == "actuales" else ""
    q_historial = request.query_params.get("q_historial")
    if q_historial is None:
        q_historial = q if tab == "historial" else ""
    retention_days = 7
    default_ttl_minutes = 10
    active_items: list[dict[str, Any]] = []
    history_items: list[dict[str, Any]] = []
    try:
        data_active = await api(
            "GET",
            "/api/v1/agent-work/active",
            params={"q": q_actuales} if q_actuales else None,
        )
        active_items = data_active.get("items") or []
        data_hist = await api(
            "GET",
            "/api/v1/agent-work/history",
            params={"q": q_historial} if q_historial else None,
        )
        history_items = data_hist.get("items") or []
        retention_days = int(data_hist.get("retention_days") or 7)
        stats = await api("GET", "/api/dashboard")
        retention_days = int(stats.get("history_retention_days") or retention_days)
        settings = await api("GET", "/api/v1/agent-work/settings")
        default_ttl_minutes = int(settings.get("default_ttl_minutes") or 10)
    except Exception as exc:
        flash(request, str(exc), "error")
    return templates.TemplateResponse(
        "reclamos.html",
        await template_ctx(
            request,
            page="reclamos",
            active_tab=tab,
            active_items=active_items,
            history_items=history_items,
            q_actuales=q_actuales,
            q_historial=q_historial,
            retention_days=retention_days,
            default_ttl_minutes=default_ttl_minutes,
        ),
    )


def _admin_borrar_redirect(tab: str) -> str:
    return f"/reclamos?tab={tab}"


@app.post("/reclamos/borrar-actuales")
async def reclamos_borrar_actuales(request: Request):
    if redir := require_login(request):
        return redir
    user = session_user(request) or {}
    if user.get("role") != "admin":
        flash(request, "Solo administradores pueden borrar reclamos activos", "error")
        return RedirectResponse(_admin_borrar_redirect("actuales"), status_code=303)
    form = await request.form()
    if form.get("confirmar") != "1":
        flash(request, "Confirmá el borrado", "error")
        return RedirectResponse(_admin_borrar_redirect("actuales"), status_code=303)
    try:
        data = await api("DELETE", "/api/v1/agent-work/active")
        n = int(data.get("deleted") or 0)
        flash(request, f"Reclamos activos borrados ({n})")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse(_admin_borrar_redirect("actuales"), status_code=303)


@app.post("/reclamos/guardar-configuracion")
async def reclamos_guardar_configuracion(
    request: Request,
    ttl_minutes: int = Form(...),
):
    if redir := require_login(request):
        return redir
    user = session_user(request) or {}
    if user.get("role") != "admin":
        flash(request, "Solo administradores pueden cambiar la configuración", "error")
        return RedirectResponse(_admin_borrar_redirect("configuracion"), status_code=303)
    ttl = max(1, min(int(ttl_minutes), 1440))
    try:
        await api(
            "PATCH",
            "/api/v1/agent-work/settings",
            json={"default_ttl_minutes": ttl},
        )
        flash(request, f"Tiempo máximo de reclamo: {ttl} minutos")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse(_admin_borrar_redirect("configuracion"), status_code=303)


@app.post("/reclamos/borrar-historial-fila")
async def reclamos_borrar_historial_fila(request: Request, claim_id: str = Form(...)):
    if redir := require_login(request):
        return redir
    cid = (claim_id or "").strip()
    if not cid:
        flash(request, "Falta el id del reclamo", "error")
        return RedirectResponse(_admin_borrar_redirect("historial"), status_code=303)
    try:
        await api("DELETE", f"/api/v1/agent-work/claims/{cid}")
        flash(request, "Entrada del historial eliminada")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse(_admin_borrar_redirect("historial"), status_code=303)


@app.post("/reclamos/borrar-historial")
async def reclamos_borrar_historial(request: Request):
    if redir := require_login(request):
        return redir
    form = await request.form()
    if form.get("confirmar") != "1":
        flash(request, "Confirmá el borrado", "error")
        return RedirectResponse(_admin_borrar_redirect("historial"), status_code=303)
    try:
        data = await api("DELETE", "/api/v1/agent-work/history")
        n = int(data.get("deleted") or 0)
        flash(request, f"Historial borrado ({n} filas)")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse(_admin_borrar_redirect("historial"), status_code=303)


@app.post("/historial/borrar")
async def historial_borrar_legacy(request: Request):
    return await reclamos_borrar_historial(request)


@app.post("/bloqueados/borrar-actuales")
async def bloqueados_borrar_actuales_legacy(request: Request):
    return await reclamos_borrar_actuales(request)


@app.post("/bloqueados/borrar-historial")
async def bloqueados_borrar_historial_legacy(request: Request):
    return await reclamos_borrar_historial(request)


@app.get("/reglas", response_class=HTMLResponse)
async def reglas(request: Request):
    if redir := require_login(request):
        return redir
    q = request.query_params.get("q") or ""
    try:
        data = await api("GET", "/api/v1/policies", params={"q": q} if q else None)
        items = data.get("items") or []
    except Exception as exc:
        items = []
        flash(request, str(exc), "error")
    return templates.TemplateResponse(
        "reglas.html",
        await template_ctx(request, page="reglas", policies=items, q=q),
    )


@app.post("/reglas/crear")
async def reglas_crear(
    request: Request,
    name: str = Form(...),
    scope_key: str = Form(...),
    body: str = Form(...),
    policy_kind: str = Form("requirement"),
    severity: str = Form("warn"),
    scope_match: str = Form("prefix"),
):
    if redir := require_login(request):
        return redir
    try:
        await api(
            "POST",
            "/api/v1/policies",
            json={
                "name": name,
                "scope_key": scope_key,
                "body": body,
                "policy_kind": policy_kind,
                "severity": severity,
                "scope_match": scope_match,
            },
        )
        flash(request, "Regla creada")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse("/reglas", status_code=303)


@app.get("/reglas/{policy_id}/editar", response_class=HTMLResponse)
async def reglas_editar_page(request: Request, policy_id: int):
    if redir := require_login(request):
        return redir
    try:
        policy = await api("GET", f"/api/v1/policies/{policy_id}")
    except Exception as exc:
        flash(request, str(exc), "error")
        return RedirectResponse("/reglas", status_code=303)
    return templates.TemplateResponse(
        "reglas_editar.html",
        await template_ctx(request, page="reglas", policy=policy),
    )


@app.post("/reglas/{policy_id}/editar")
async def reglas_editar_post(
    request: Request,
    policy_id: int,
    name: str = Form(...),
    scope_key: str = Form(...),
    scope_type: str = Form("path"),
    body: str = Form(...),
    policy_kind: str = Form("requirement"),
    severity: str = Form("warn"),
    scope_match: str = Form("prefix"),
    enabled: str | None = Form(None),
):
    if redir := require_login(request):
        return redir
    try:
        await api(
            "PATCH",
            f"/api/v1/policies/{policy_id}",
            json={
                "name": name,
                "scope_key": scope_key,
                "scope_type": scope_type,
                "body": body,
                "policy_kind": policy_kind,
                "severity": severity,
                "scope_match": scope_match,
                "enabled": enabled == "1",
            },
        )
        flash(request, "Regla actualizada")
    except Exception as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/reglas/{policy_id}/editar", status_code=303)
    return RedirectResponse("/reglas", status_code=303)


@app.post("/reglas/{policy_id}/eliminar")
async def reglas_eliminar(request: Request, policy_id: int):
    if redir := require_login(request):
        return redir
    try:
        await api("DELETE", f"/api/v1/policies/{policy_id}")
        flash(request, "Regla eliminada")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse("/reglas", status_code=303)


@app.get("/perfil", response_class=HTMLResponse)
async def perfil(request: Request):
    if redir := require_login(request):
        return redir
    return templates.TemplateResponse(
        "profile.html",
        await template_ctx(request, page="profile", oidc_enabled=OIDC_ENABLED),
    )


@app.get("/config", response_class=HTMLResponse)
async def config(request: Request):
    if redir := require_login(request):
        return redir
    user = session_user(request) or {}
    tokens: list[dict[str, Any]] = []
    users: list[dict[str, Any]] = []
    if user.get("role") == "admin":
        try:
            tokens = await api("GET", "/api/tokens")
            users = await api("GET", "/api/users")
        except Exception:
            log.exception("config admin")
    retention_days = 7
    try:
        hist = await api("GET", "/api/v1/agent-work/history", params={"limit": 1})
        retention_days = int(hist.get("retention_days") or 7)
    except Exception:
        pass
    return templates.TemplateResponse(
        "config.html",
        await template_ctx(
            request,
            page="config",
            oidc_enabled=OIDC_ENABLED,
            oidc_issuer=OIDC_ISSUER or "—",
            import_ok=request.query_params.get("import_ok") == "1",
            active_tab=request.query_params.get("tab") or "apariencia",
            api_tokens=tokens,
            app_users=users,
            new_api_token=request.session.pop("new_api_token", None),
            new_api_token_name=request.session.pop("new_api_token_name", None),
            current_user_id=user.get("id"),
            retention_days=retention_days,
        ),
    )


@app.post("/config/api/crear")
async def config_create_token(request: Request, name: str = Form(...)):
    if redir := require_login(request):
        return redir
    try:
        created = await api("POST", "/api/tokens", json={"name": name})
        request.session["new_api_token"] = created["token"]
        request.session["new_api_token_name"] = created["name"]
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse("/config?tab=api", status_code=303)


@app.post("/config/api/revocar")
async def config_revoke_token(request: Request, token_id: int = Form(...)):
    if redir := require_login(request):
        return redir
    await api("DELETE", f"/api/tokens/{token_id}")
    flash(request, "Token revocado")
    return RedirectResponse("/config?tab=api", status_code=303)


@app.post("/config/usuarios/guardar")
async def config_save_user(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    role: str = Form("readonly"),
    user_id: str = Form(""),
):
    if redir := require_login(request):
        return redir
    payload: dict[str, Any] = {"username": username, "role": role, "password": password or None}
    if user_id.isdigit():
        payload["user_id"] = int(user_id)
    try:
        await api("POST", "/api/users", json=payload)
        flash(request, "Usuario guardado")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse("/config?tab=usuarios", status_code=303)


@app.post("/config/usuarios/eliminar")
async def config_delete_user(request: Request, user_id: int = Form(...)):
    if redir := require_login(request):
        return redir
    try:
        await api("DELETE", f"/api/users/{user_id}")
        flash(request, "Usuario eliminado")
    except Exception as exc:
        flash(request, str(exc), "error")
    return RedirectResponse("/config?tab=usuarios", status_code=303)


def _token_ok(request: Request) -> bool:
    auth = request.headers.get("authorization") or ""
    x_tok = request.headers.get("x-api-token") or ""
    if auth.lower().startswith("bearer ") and auth[7:].strip() == API_TOKEN:
        return True
    return x_tok.strip() == API_TOKEN


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
async def proxy_api(request: Request, path: str):
    if not _token_ok(request) and (redir := require_login(request)):
        return redir
    body = None
    if request.method in ("POST", "PATCH", "PUT"):
        try:
            body = await request.json()
        except Exception:
            body = None
    headers = {"Authorization": f"Bearer {API_TOKEN}", "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.request(
            request.method,
            f"{BACKEND_URL}/api/{path}",
            headers=headers,
            json=body,
            params=dict(request.query_params),
        )
    if r.status_code == 204 or not r.content:
        return Response(status_code=r.status_code)
    try:
        return JSONResponse(r.json(), status_code=r.status_code)
    except Exception:
        return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))


@app.get("/config/exportar")
async def config_export(request: Request):
    if redir := require_login(request):
        return redir
    data = await api("GET", "/api/export")
    return JSONResponse(
        data,
        headers={"Content-Disposition": "attachment; filename=ai-ttl-backup.json"},
    )


@app.post("/config/importar")
async def config_import(request: Request):
    if redir := require_login(request):
        return redir
    form = await request.form()
    if form.get("confirmar") != "1":
        flash(request, "Confirmá el reemplazo", "error")
        return RedirectResponse("/config?tab=backup", status_code=303)
    upload = form.get("backup")
    if not upload:
        flash(request, "Falta archivo", "error")
        return RedirectResponse("/config?tab=backup", status_code=303)
    raw = await upload.read()
    payload = json.loads(raw.decode("utf-8"))
    payload["replace"] = True
    await api("POST", "/api/import", json=payload)
    return RedirectResponse("/config?tab=backup&import_ok=1", status_code=303)


@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(ROOT / "static" / "sw.js", media_type="application/javascript")


@app.get("/manifest.webmanifest")
async def manifest() -> Response:
    body = {
        "name": APP_NAME,
        "short_name": "TTL",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0f1419",
        "theme_color": "#0f1419",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        ],
    }
    return JSONResponse(body, media_type="application/manifest+json")