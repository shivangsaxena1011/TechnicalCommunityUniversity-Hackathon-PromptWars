"""Server-side authentication, PBKDF2-HMAC-SHA256 password hashing, RBAC, and canonical hashing."""

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import Header, HTTPException, status

from app.config import ROLE_PERMISSIONS, settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_password(password: str, salt_hex: Optional[str] = None) -> tuple[str, str]:
    """Hash password with PBKDF2-HMAC-SHA256 (600,000 iterations)."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return dk.hex(), salt.hex()


def verify_password(password: str, expected_hash: str, salt_hex: str) -> bool:
    dk_hex, _ = hash_password(password, salt_hex)
    return hmac.compare_digest(dk_hex, expected_hash)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def canonical_payload_sha256(payload: Dict[str, Any]) -> str:
    """Server-side deterministic SHA-256 hash of normalized request intent."""
    normalized: Dict[str, Any] = {}
    for k in sorted(payload.keys()):
        v = payload[k]
        if isinstance(v, str):
            v = v.strip()
        normalized[k] = v
    serialized = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def create_session(conn: sqlite3.Connection, user_id: str, role: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    t_hash = hash_token(raw_token)
    now = utc_now()
    expires = now + timedelta(hours=settings.session_ttl_hours)
    conn.execute(
        """
        INSERT INTO sessions (token_hash, user_id, role, created_at, expires_at, revoked_at)
        VALUES (?, ?, ?, ?, ?, NULL)
        """,
        (t_hash, user_id, role, now.strftime("%Y-%m-%dT%H:%M:%SZ"), expires.strftime("%Y-%m-%dT%H:%M:%SZ")),
    )
    return raw_token


def revoke_session(conn: sqlite3.Connection, raw_token: str) -> None:
    t_hash = hash_token(raw_token)
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (utc_now_iso(), t_hash),
    )


def resolve_actor(conn: sqlite3.Connection, authorization: Optional[str]) -> Dict[str, str]:
    """Resolve authenticated actor identity and server-side role from Bearer token."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization Bearer token",
        )
    raw_token = authorization[len("Bearer "):].strip()
    t_hash = hash_token(raw_token)
    row = conn.execute(
        """
        SELECT s.user_id, s.role, s.expires_at, s.revoked_at, u.username, u.is_active, u.facility_id
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ?
        """,
        (t_hash,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session token")
    if row["revoked_at"] is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been revoked")
    if not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account is inactive")
    expires_dt = datetime.strptime(row["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    if utc_now() > expires_dt:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has expired")
    return {
        "actor_id": row["user_id"],
        "actor_role": row["role"],
        "username": row["username"],
        "facility_id": row["facility_id"] or "",
        "token": raw_token,
    }


def require_permission(actor: Dict[str, str], permission: str) -> None:
    role = actor.get("actor_role", "")
    allowed = ROLE_PERMISSIONS.get(role, set())
    if permission not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' lacks required permission '{permission}'",
        )


def log_audit(
    conn: sqlite3.Connection,
    actor_id: str,
    actor_role: str,
    action_type: str,
    entity_type: str,
    entity_id: str,
    previous_state: Optional[str],
    new_state: Optional[str],
    details: Dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (id, timestamp, actor_id, actor_role, action_type, entity_type, entity_id, previous_state, new_state, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"AUD-{secrets.token_hex(6)}",
            utc_now_iso(),
            actor_id,
            actor_role,
            action_type,
            entity_type,
            entity_id,
            previous_state,
            new_state,
            json.dumps(details, sort_keys=True),
        ),
    )
