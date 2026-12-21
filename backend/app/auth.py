import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import RevokedSession, User

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    role: str
    user: User | None
    permissions: frozenset[str] = frozenset()
    method: str | None = None
    digest: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None
    google_version: int | None = None
    google_config: str | None = None


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(phone: str, otp: str) -> str:
    pepper = get_settings().otp_pepper.get_secret_value().encode()
    return hmac.new(pepper, f"{phone}:{otp}".encode(), hashlib.sha256).hexdigest()


def issue_token(
    role: str,
    user_id: int | None = None,
    permissions: tuple[str, ...] = (),
    ttl_minutes: int | None = None,
    method: str | None = None,
    google_version: int | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id) if user_id is not None else "admin",
        "role": role,
        "iss": "namma-ride-private-test",
        "iat": now,
        "jti": secrets.token_urlsafe(24),
        "exp": now + timedelta(minutes=ttl_minutes or settings.jwt_ttl_minutes),
        "permissions": list(permissions),
        "amr": method,
        "gsv": google_version,
        "gcf": google_session_config() if method == "google" else None,
    }
    return jwt.encode(
        payload, settings.jwt_secret.get_secret_value(), algorithm="HS256"
    )


def google_session_config() -> str | None:
    settings = get_settings()
    audience = settings.google_server_client_id.strip()
    if not audience:
        return None
    return hashlib.sha256(
        f"{audience}\n{settings.google_session_generation}".encode()
    ).hexdigest()


def google_session_valid(principal: Principal, user: User | None) -> bool:
    return (
        user is not None
        and user.is_active
        and not user.driver_suspended
        and user.google_subject is not None
        and principal.expires_at is not None
        and datetime.now(UTC).timestamp() < principal.expires_at
        and principal.google_version is not None
        and principal.google_version == user.google_session_version
        and principal.google_config is not None
        and principal.google_config == google_session_config()
    )


def current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if credentials is None:
        raise HTTPException(401, "Bearer token required")
    try:
        payload = jwt.decode(
            credentials.credentials,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="namma-ride-private-test",
            options={"require": ["exp"]},
        )
        role, subject = payload["role"], payload["sub"]
        permissions = frozenset(payload.get("permissions", []))
    except (InvalidTokenError, KeyError):
        raise HTTPException(401, "Invalid or expired token") from None
    if role == "admin" and subject == "admin":
        return Principal(role="admin", user=None, permissions=permissions)
    # Hash the signed header and payload, independent of signature encoding.
    signed = credentials.credentials.rsplit(".", 1)[0]
    digest = hashlib.sha256(signed.encode()).hexdigest()
    if db.get(RevokedSession, digest):
        raise HTTPException(401, "Session ended")
    user = db.get(User, int(subject)) if str(subject).isdigit() else None
    if user is None or user.role != role:
        raise HTTPException(401, "User no longer exists")
    if not user.is_active:
        raise HTTPException(403, "Account is inactive")
    if user.role == "driver" and user.driver_suspended:
        raise HTTPException(403, "Driver account is suspended")
    principal = Principal(
        role=role,
        user=user,
        digest=digest,
        method=payload.get("amr"),
        issued_at=payload.get("iat"),
        expires_at=payload.get("exp"),
        google_version=payload.get("gsv"),
        google_config=payload.get("gcf"),
    )
    if principal.method == "google" and not google_session_valid(principal, user):
        raise HTTPException(401, "Google session ended; sign in again")
    return principal


def require_role(*roles: str):
    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role not in roles:
            raise HTTPException(403, "Role not permitted")
        return principal

    return dependency


def require_permission(permission: str):
    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role != "admin" or permission not in principal.permissions:
            raise HTTPException(403, "Permission not granted")
        return principal

    return dependency
