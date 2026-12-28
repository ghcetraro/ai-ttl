"""Lógica de reclamos (leases advisory) y políticas."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

DEFAULT_TTL_SECONDS = 600
SETTING_DEFAULT_CLAIM_TTL = "default_claim_ttl_seconds"


def default_ttl_seconds(conn: psycopg.Connection) -> int:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = %s",
        (SETTING_DEFAULT_CLAIM_TTL,),
    ).fetchone()
    if row and row.get("value"):
        try:
            return max(60, min(int(row["value"]), 86_400))
        except ValueError:
            pass
    return DEFAULT_TTL_SECONDS


def set_default_ttl_seconds(conn: psycopg.Connection, seconds: int) -> int:
    ttl = max(60, min(int(seconds), 86_400))
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """,
        (SETTING_DEFAULT_CLAIM_TTL, str(ttl)),
    )
    return ttl


def history_retention_days() -> int:
    import os

    try:
        return max(1, min(int(os.getenv("CLAIM_HISTORY_RETENTION_DAYS", "7")), 365))
    except ValueError:
        return 7


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def expire_stale(conn: psycopg.Connection) -> int:
    now = utc_now()
    cur = conn.execute(
        """
        UPDATE agent_work_claims
        SET status = 'expired', ended_at = %s
        WHERE status = 'active' AND expires_at < %s
        """,
        (now, now),
    )
    return cur.rowcount


def normalize_scope_key(scope_type: str, scope_key: str) -> tuple[str, str]:
    st = (scope_type or "path").strip().lower()
    if st not in {"path", "slug", "project"}:
        st = "path"
    key = scope_key.strip()
    if not key:
        raise ValueError("scope_key vacío")
    return st, key


def list_active(
    conn: psycopg.Connection,
    *,
    scope_key: str | None = None,
    scope_type: str | None = None,
    path: str | None = None,
    slug: str | None = None,
    project_id: str | None = None,
    include_children: bool = False,
    q: str | None = None,
) -> list[dict[str, Any]]:
    expire_stale(conn)
    clauses = ["status = 'active'"]
    params: list[Any] = []
    if scope_key:
        st, key = normalize_scope_key(scope_type or "path", scope_key)
        if include_children and st == "path":
            clauses.append("scope_type = %s AND scope_key LIKE %s")
            params.extend([st, f"{key.rstrip('/')}%"])
        else:
            clauses.append("scope_type = %s AND scope_key = %s")
            params.extend([st, key])
    elif path:
        key = path.strip()
        if include_children:
            clauses.append("scope_type = 'path' AND scope_key LIKE %s")
            params.append(f"{key.rstrip('/')}%")
        else:
            clauses.append("scope_type = 'path' AND scope_key = %s")
            params.append(key)
    elif slug:
        clauses.append("scope_type = 'slug' AND scope_key = %s")
        params.append(slug.strip())
    elif project_id:
        clauses.append("scope_type = 'project' AND scope_key = %s")
        params.append(project_id.strip())
    if q:
        like = f"%{q.strip()}%"
        clauses.append(
            "(scope_key ILIKE %s OR title ILIKE %s OR owner_id ILIKE %s)"
        )
        params.extend([like, like, like])
    where = " AND ".join(clauses)
    rows = conn.execute(
        f"SELECT * FROM agent_work_claims WHERE {where} ORDER BY started_at DESC",
        params,
    ).fetchall()
    return [claim_row(r) for r in rows]


def list_claim_history(
    conn: psycopg.Connection,
    *,
    q: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    purge_claim_history_by_retention(conn, history_retention_days())
    lim = max(1, min(int(limit), 500))
    clauses = ["status <> 'active'"]
    params: list[Any] = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(scope_key ILIKE %s OR title ILIKE %s OR owner_id ILIKE %s)"
        )
        params.extend([like, like, like])
    where = " AND ".join(clauses)
    params.append(lim)
    rows = conn.execute(
        f"""
        SELECT * FROM agent_work_claims
        WHERE {where}
        ORDER BY COALESCE(ended_at, started_at, created_at) DESC
        LIMIT %s
        """,
        params,
    ).fetchall()
    return [claim_row(r) for r in rows]


def purge_claim_history_by_retention(
    conn: psycopg.Connection, days: int | None = None
) -> int:
    days = days if days is not None else history_retention_days()
    days = max(1, min(int(days), 365))
    cutoff = utc_now() - timedelta(days=days)
    cur = conn.execute(
        """
        DELETE FROM agent_work_claims
        WHERE status <> 'active'
          AND COALESCE(ended_at, started_at, created_at) < %s
        """,
        (cutoff,),
    )
    return cur.rowcount


def delete_all_claim_history(conn: psycopg.Connection) -> int:
    cur = conn.execute(
        "DELETE FROM agent_work_claims WHERE status <> 'active'",
    )
    return cur.rowcount


def delete_all_active_claims(conn: psycopg.Connection) -> int:
    expire_stale(conn)
    cur = conn.execute(
        "DELETE FROM agent_work_claims WHERE status = 'active'",
    )
    return cur.rowcount


def delete_history_claim(conn: psycopg.Connection, claim_id: str) -> bool:
    cur = conn.execute(
        """
        DELETE FROM agent_work_claims
        WHERE id = %s::uuid AND status <> 'active'
        """,
        (claim_id.strip(),),
    )
    return cur.rowcount > 0


def check_conflict(
    conn: psycopg.Connection,
    *,
    scope_key: str,
    scope_type: str = "path",
    owner_id: str | None = None,
    include_children: bool = False,
) -> dict[str, Any]:
    active = list_active(
        conn,
        scope_key=scope_key,
        scope_type=scope_type,
        include_children=include_children,
    )
    conflicts = [
        c
        for c in active
        if not owner_id or c.get("owner_id") != owner_id
    ]
    policies = matching_policies(
        conn,
        scope_type=scope_type,
        scope_key=scope_key,
    )
    return {
        "safe": len(conflicts) == 0,
        "conflicts": conflicts,
        "policies": policies,
        "scope_type": scope_type,
        "scope_key": scope_key,
    }


def create_claim(
    conn: psycopg.Connection,
    *,
    scope_key: str,
    scope_type: str = "path",
    branch: str | None = None,
    title: str | None = None,
    owner_id: str,
    owner_kind: str = "agent",
    owner_meta: dict[str, Any] | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    hub_job_id: str | None = None,
    tablero_issue_id: int | None = None,
) -> dict[str, Any]:
    if not owner_id.strip():
        raise ValueError("owner_id requerido")
    ttl = max(60, min(int(ttl_seconds), 86_400))
    st, key = normalize_scope_key(scope_type, scope_key)
    now = utc_now()
    expires = now + timedelta(seconds=ttl)
    claim_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO agent_work_claims (
            id, scope_type, scope_key, branch, status, title,
            owner_id, owner_kind, owner_meta, hub_job_id, tablero_issue_id,
            created_at, started_at, last_heartbeat_at, expires_at
        ) VALUES (
            %s, %s, %s, %s, 'active', %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s
        )
        """,
        (
            claim_id,
            st,
            key,
            (branch or "").strip() or None,
            (title or "").strip() or None,
            owner_id.strip(),
            (owner_kind or "agent").strip()[:32],
            Jsonb(owner_meta) if owner_meta else None,
            (hub_job_id or "").strip() or None,
            tablero_issue_id,
            now,
            now,
            now,
            expires,
        ),
    )
    row = conn.execute(
        "SELECT * FROM agent_work_claims WHERE id = %s", (claim_id,)
    ).fetchone()
    return claim_row(row)


def heartbeat(
    conn: psycopg.Connection,
    claim_id: str,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict[str, Any]:
    ttl = max(60, min(int(ttl_seconds), 86_400))
    now = utc_now()
    expires = now + timedelta(seconds=ttl)
    row = conn.execute(
        "SELECT * FROM agent_work_claims WHERE id = %s", (claim_id,)
    ).fetchone()
    if not row:
        raise LookupError("claim no encontrado")
    if row["status"] != "active":
        raise ValueError(f"claim en estado {row['status']}")
    conn.execute(
        """
        UPDATE agent_work_claims
        SET last_heartbeat_at = %s, expires_at = %s
        WHERE id = %s
        """,
        (now, expires, claim_id),
    )
    row = conn.execute(
        "SELECT * FROM agent_work_claims WHERE id = %s", (claim_id,)
    ).fetchone()
    return claim_row(row)


def release_claim(
    conn: psycopg.Connection,
    claim_id: str,
    *,
    status: str = "completed",
) -> dict[str, Any]:
    st = (status or "completed").strip().lower()
    if st not in {"completed", "cancelled"}:
        raise ValueError("status debe ser completed o cancelled")
    now = utc_now()
    row = conn.execute(
        "SELECT * FROM agent_work_claims WHERE id = %s", (claim_id,)
    ).fetchone()
    if not row:
        raise LookupError("claim no encontrado")
    if row["status"] not in {"active", "expired"}:
        raise ValueError(f"claim ya cerrado ({row['status']})")
    conn.execute(
        """
        UPDATE agent_work_claims
        SET status = %s, ended_at = %s
        WHERE id = %s
        """,
        (st, now, claim_id),
    )
    row = conn.execute(
        "SELECT * FROM agent_work_claims WHERE id = %s", (claim_id,)
    ).fetchone()
    return claim_row(row)


def claim_row(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    meta = row.get("owner_meta")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except json.JSONDecodeError:
            meta = None
    out = dict(row)
    out["id"] = str(out["id"])
    out["owner_meta"] = meta
    for k in (
        "created_at",
        "started_at",
        "last_heartbeat_at",
        "expires_at",
        "ended_at",
        "valid_from",
        "valid_until",
        "updated_at",
    ):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    return out


def matching_policies(
    conn: psycopg.Connection,
    *,
    scope_type: str,
    scope_key: str,
) -> list[dict[str, Any]]:
    now = utc_now()
    st, key = normalize_scope_key(scope_type, scope_key)
    rows = conn.execute(
        """
        SELECT * FROM scope_policies
        WHERE enabled = TRUE
          AND (valid_from IS NULL OR valid_from <= %s)
          AND (valid_until IS NULL OR valid_until >= %s)
        ORDER BY id ASC
        """,
        (now, now),
    ).fetchall()
    matched: list[dict[str, Any]] = []
    for r in rows:
        if not _policy_applies(r, st, key):
            continue
        matched.append(policy_row(r))
    return matched


def _policy_applies(row: dict[str, Any], scope_type: str, scope_key: str) -> bool:
    pst = (row.get("scope_type") or "path").lower()
    pkey = (row.get("scope_key") or "").strip()
    match = (row.get("scope_match") or "prefix").lower()
    if pst != scope_type:
        return False
    if match == "exact":
        return scope_key == pkey
    if match == "prefix":
        return scope_key == pkey or scope_key.startswith(pkey.rstrip("/") + "/") or (
            pkey and scope_key.startswith(pkey)
        )
    if match == "glob":
        import fnmatch

        return fnmatch.fnmatch(scope_key, pkey)
    return scope_key.startswith(pkey)


def list_policies(conn: psycopg.Connection, q: str | None = None) -> list[dict[str, Any]]:
    params: list[Any] = []
    sql = "SELECT * FROM scope_policies"
    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += " WHERE name ILIKE %s OR scope_key ILIKE %s OR body ILIKE %s"
        params = [like, like, like]
    sql += " ORDER BY scope_key, id"
    rows = conn.execute(sql, params).fetchall()
    return [policy_row(r) for r in rows]


def get_policy(conn: psycopg.Connection, policy_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM scope_policies WHERE id = %s", (policy_id,)
    ).fetchone()
    return policy_row(row) if row else None


def create_policy(conn: psycopg.Connection, data: dict[str, Any]) -> dict[str, Any]:
    now = utc_now()
    st, key = normalize_scope_key(data.get("scope_type", "path"), data["scope_key"])
    row = conn.execute(
        """
        INSERT INTO scope_policies (
            name, scope_type, scope_key, scope_match, policy_kind, severity,
            body, enabled, valid_from, valid_until, created_at, updated_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            data["name"].strip()[:120],
            st,
            key,
            (data.get("scope_match") or "prefix").strip()[:16],
            (data.get("policy_kind") or "requirement").strip()[:16],
            (data.get("severity") or "warn").strip()[:16],
            data["body"].strip(),
            bool(data.get("enabled", True)),
            data.get("valid_from"),
            data.get("valid_until"),
            now,
            now,
        ),
    ).fetchone()
    return policy_row(row)


def update_policy(
    conn: psycopg.Connection, policy_id: int, data: dict[str, Any]
) -> dict[str, Any] | None:
    existing = get_policy(conn, policy_id)
    if not existing:
        return None
    now = utc_now()
    fields = []
    params: list[Any] = []
    for key, col in [
        ("name", "name"),
        ("scope_type", "scope_type"),
        ("scope_key", "scope_key"),
        ("scope_match", "scope_match"),
        ("policy_kind", "policy_kind"),
        ("severity", "severity"),
        ("body", "body"),
        ("enabled", "enabled"),
        ("valid_from", "valid_from"),
        ("valid_until", "valid_until"),
    ]:
        if key in data and data[key] is not None:
            fields.append(f"{col} = %s")
            params.append(data[key])
    if not fields:
        return existing
    fields.append("updated_at = %s")
    params.append(now)
    params.append(policy_id)
    conn.execute(
        f"UPDATE scope_policies SET {', '.join(fields)} WHERE id = %s",
        params,
    )
    return get_policy(conn, policy_id)


def delete_policy(conn: psycopg.Connection, policy_id: int) -> bool:
    cur = conn.execute("DELETE FROM scope_policies WHERE id = %s", (policy_id,))
    return cur.rowcount > 0


def policy_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for k in ("created_at", "updated_at", "valid_from", "valid_until"):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    return out


def dashboard_stats(conn: psycopg.Connection) -> dict[str, Any]:
    expire_stale(conn)
    row = conn.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM agent_work_claims WHERE status = 'active') AS active_claims,
          (SELECT COUNT(*) FROM scope_policies WHERE enabled) AS active_policies
        """
    ).fetchone()
    return {
        "active_claims": int(row["active_claims"]),
        "active_policies": int(row["active_policies"]),
        "history_retention_days": history_retention_days(),
        "default_ttl_seconds": default_ttl_seconds(conn),
    }