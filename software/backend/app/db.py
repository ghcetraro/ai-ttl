"""Persistencia PostgreSQL ai-ttl (auth + init)."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://ai-ttl:change-me@db:5432/ai-ttl",
)
SERVICE_USER = os.getenv("SERVICE_USER", "admin")
SERVICE_PASSWORD = os.getenv("SERVICE_PASSWORD", "change-me")
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return f"pbkdf2${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, salt, digest = stored.split("$", 2)
    except ValueError:
        return False
    if kind != "pbkdf2":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return secrets.compare_digest(dk.hex(), digest)


@contextmanager
def db() -> Iterator[psycopg.Connection]:
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _statements(sql: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            parts.append("\n".join(buf))
            buf = []
    if buf:
        parts.append("\n".join(buf))
    return parts


def init_db() -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with db() as conn:
        for statement in _statements(sql):
            conn.execute(statement)
        seed_policies(conn)
        ensure_service_user(conn)
        ensure_helm_token(conn)
        ensure_default_claim_ttl(conn)


def ensure_default_claim_ttl(conn: psycopg.Connection) -> None:
    from .claims import SETTING_DEFAULT_CLAIM_TTL, DEFAULT_TTL_SECONDS

    row = conn.execute(
        "SELECT 1 FROM app_settings WHERE key = %s",
        (SETTING_DEFAULT_CLAIM_TTL,),
    ).fetchone()
    if row:
        return
    raw = os.getenv("DEFAULT_CLAIM_TTL_SECONDS", str(DEFAULT_TTL_SECONDS))
    try:
        seconds = max(60, min(int(raw), 86_400))
    except ValueError:
        seconds = DEFAULT_TTL_SECONDS
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (key) DO NOTHING
        """,
        (SETTING_DEFAULT_CLAIM_TTL, str(seconds)),
    )


def ensure_helm_token(conn: psycopg.Connection) -> None:
    token = os.getenv("API_TOKEN", "").strip()
    if not token:
        return
    row = conn.execute("SELECT id FROM api_tokens WHERE name = %s", ("helm",)).fetchone()
    if row:
        conn.execute("UPDATE api_tokens SET token = %s WHERE name = %s", (token, "helm"))
        return
    conn.execute(
        "INSERT INTO api_tokens (name, token, created_at) VALUES (%s, %s, %s)",
        ("helm", token, _utc_now()),
    )


def ensure_service_user(conn: psycopg.Connection) -> None:
    now = _utc_now()
    row = conn.execute("SELECT * FROM users WHERE username = %s", (SERVICE_USER,)).fetchone()
    hashed = hash_password(SERVICE_PASSWORD)
    if row is None:
        conn.execute(
            """
            INSERT INTO users (username, email, password_hash, role, auth_type, created_at)
            VALUES (%s, %s, %s, 'admin', 'local', %s)
            """,
            (SERVICE_USER, "admin@local", hashed, now),
        )
        return
    if row["auth_type"] == "local":
        conn.execute(
            "UPDATE users SET password_hash = %s, role = 'admin', email = %s WHERE id = %s",
            (hashed, row["email"] or "admin@local", row["id"]),
        )


def seed_policies(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT COUNT(*) AS c FROM scope_policies").fetchone()
    if row and int(row["c"]) > 0:
        return
    now = datetime.now(timezone.utc).replace(microsecond=0)
    samples = [
        (
            "No desplegar sin pedido",
            "path",
            "infra/",
            "prefix",
            "requirement",
            "warn",
            "Antes de tocar infraestructura: confirmá el cambio y no fuerces un deploy salvo pedido explícito.",
        ),
        (
            "Revisar tests antes de editar",
            "path",
            "apps/",
            "prefix",
            "requirement",
            "warn",
            "Antes de editar una app: mirá los tests y el alcance del path reclamado.",
        ),
    ]
    for name, st, key, match, kind, severity, body in samples:
        conn.execute(
            """
            INSERT INTO scope_policies (
                name, scope_type, scope_key, scope_match, policy_kind, severity,
                body, enabled, created_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,TRUE,%s,%s)
            """,
            (name, st, key, match, kind, severity, body, now, now),
        )


def public_user(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "role": row["role"],
        "auth_type": row["auth_type"],
        "oidc_sub": row.get("oidc_sub") or "",
        "created_at": row["created_at"],
    }


def authenticate(conn: psycopg.Connection, username: str, password: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM users WHERE username = %s AND auth_type = 'local'",
        (username.strip(),),
    ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    return public_user(row)


def ensure_oidc_user(conn: psycopg.Connection, email: str, name: str, sub: str) -> dict[str, Any]:
    now = _utc_now()
    row = None
    if sub:
        row = conn.execute("SELECT * FROM users WHERE oidc_sub = %s", (sub,)).fetchone()
    if row is None and email:
        row = conn.execute(
            "SELECT * FROM users WHERE email = %s AND auth_type = 'oidc'",
            (email,),
        ).fetchone()
    if row:
        return public_user(row)  # type: ignore[return-value]
    username = (email or name or sub or "oidc").strip()[:80]
    base = username
    n = 1
    while conn.execute("SELECT 1 FROM users WHERE username = %s", (username,)).fetchone():
        n += 1
        username = f"{base}-{n}"
    cur = conn.execute(
        """
        INSERT INTO users (username, email, password_hash, role, auth_type, oidc_sub, created_at)
        VALUES (%s, %s, '', 'readonly', 'oidc', %s, %s)
        RETURNING *
        """,
        (username, email or "", sub or "", now),
    )
    return public_user(cur.fetchone())  # type: ignore[return-value]


def list_users(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM users ORDER BY username").fetchall()
    return [public_user(r) for r in rows]  # type: ignore[misc]


def upsert_local_user(
    conn: psycopg.Connection,
    username: str,
    password: str | None,
    role: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    role = role if role in ("admin", "readonly") else "readonly"
    now = _utc_now()
    if user_id:
        row = conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()
        if not row:
            raise ValueError("Usuario no encontrado")
        if row["username"] == SERVICE_USER:
            role = "admin"
        if password:
            conn.execute(
                "UPDATE users SET role = %s, password_hash = %s WHERE id = %s",
                (role, hash_password(password), user_id),
            )
        else:
            conn.execute("UPDATE users SET role = %s WHERE id = %s", (role, user_id))
        updated = conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()
        return public_user(updated)  # type: ignore[return-value]
    name = username.strip()
    if not name or not password or len(password) < 6:
        raise ValueError("Usuario y contraseña (mínimo 6) son obligatorios")
    cur = conn.execute(
        """
        INSERT INTO users (username, email, password_hash, role, auth_type, created_at)
        VALUES (%s, '', %s, %s, 'local', %s)
        RETURNING *
        """,
        (name, hash_password(password), role, now),
    )
    return public_user(cur.fetchone())  # type: ignore[return-value]


def delete_user(conn: psycopg.Connection, user_id: int) -> bool:
    row = conn.execute("SELECT username FROM users WHERE id = %s", (user_id,)).fetchone()
    if not row or row["username"] == SERVICE_USER:
        return False
    cur = conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return cur.rowcount > 0


def list_tokens(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, name, token, created_at FROM api_tokens ORDER BY id"
    ).fetchall()
    out = []
    for row in rows:
        token = row["token"]
        entry: dict[str, Any] = {
            "id": row["id"],
            "name": row["name"],
            "token_prefix": token[:8],
            "created_at": row["created_at"],
        }
        if row["name"] == "helm":
            entry["token"] = token
        out.append(entry)
    return out


def create_token(conn: psycopg.Connection, name: str) -> dict[str, Any]:
    if name.strip().lower() == "helm":
        raise ValueError("nombre helm reservado")
    now = _utc_now()
    token = secrets.token_urlsafe(24)
    cur = conn.execute(
        "INSERT INTO api_tokens (name, token, created_at) VALUES (%s, %s, %s) RETURNING id, name, created_at",
        (name.strip(), token, now),
    )
    row = cur.fetchone()
    return {"id": row["id"], "name": row["name"], "token": token, "created_at": row["created_at"]}


def delete_token(conn: psycopg.Connection, token_id: int) -> bool:
    row = conn.execute("SELECT name FROM api_tokens WHERE id = %s", (token_id,)).fetchone()
    if row and row["name"] == "helm":
        return False
    cur = conn.execute("DELETE FROM api_tokens WHERE id = %s", (token_id,))
    return cur.rowcount > 0


def token_exists(conn: psycopg.Connection, token: str) -> bool:
    row = conn.execute("SELECT 1 FROM api_tokens WHERE token = %s", (token,)).fetchone()
    return row is not None


def export_all(conn: psycopg.Connection) -> dict[str, Any]:
    from . import claims

    return {
        "version": 1,
        "exported_at": _utc_now(),
        "claims": claims.list_active(conn),
        "policies": claims.list_policies(conn),
    }


def import_all(conn: psycopg.Connection, payload: dict[str, Any], replace: bool = True) -> dict[str, Any]:
    if replace:
        conn.execute("DELETE FROM agent_work_claims")
        conn.execute("DELETE FROM scope_policies")
    imported = {"policies": 0}
    for p in payload.get("policies") or []:
        if isinstance(p, dict) and p.get("scope_key") and p.get("body"):
            from .claims import create_policy

            create_policy(
                conn,
                {
                    "name": p.get("name") or "importada",
                    "scope_type": p.get("scope_type", "path"),
                    "scope_key": p["scope_key"],
                    "scope_match": p.get("scope_match", "prefix"),
                    "policy_kind": p.get("policy_kind", "requirement"),
                    "severity": p.get("severity", "warn"),
                    "body": p["body"],
                    "enabled": p.get("enabled", True),
                },
            )
            imported["policies"] += 1
    return imported


def get_ui_theme(conn, username: str) -> str:
    row = conn.execute("SELECT theme FROM ui_prefs WHERE username = %s", (username,)).fetchone()
    theme = (row or {}).get("theme") or ""
    return theme if theme in {"light", "dark"} else ""


def set_ui_theme(conn, username: str, theme: str) -> str:
    value = theme if theme in {"light", "dark"} else "dark"
    conn.execute(
        """
        INSERT INTO ui_prefs (username, theme, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (username) DO UPDATE SET theme = EXCLUDED.theme, updated_at = NOW()
        """,
        (username, value),
    )
    return value


def record_ui_event(conn, username: str, kind: str, summary: str) -> None:
    conn.execute(
        "INSERT INTO ui_events (username, kind, summary) VALUES (%s, %s, %s)",
        (username[:190], kind[:40], summary[:240]),
    )


def list_ui_events(conn, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        "SELECT id, ts, username, kind, summary FROM ui_events ORDER BY ts DESC LIMIT %s",
        (max(1, min(limit, 200)),),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        ts = item.get("ts")
        if hasattr(ts, "isoformat"):
            item["ts"] = ts.isoformat()
        out.append(item)
    return out