from datetime import UTC, datetime
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import Principal, current_principal, issue_token
from app.config import get_settings
from app.database import get_db
from app.models import User
from app.routers.auth import user_out
from app.schemas import TokenOut

router = APIRouter(prefix="/api/v1/auth/google", tags=["authentication"])
issuers = {"accounts.google.com", "https://accounts.google.com"}
jwks = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", timeout=5)


class GoogleToken(BaseModel):
    id_token: SecretStr = Field(min_length=16, max_length=8192)


class GoogleLogin(GoogleToken):
    role: Literal["customer", "driver"]


def verify_google_token(token: str, audience: str) -> tuple[str, str]:
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise jwt.InvalidTokenError()
        # Unknown keys do not force a network refresh. Google rotates cached keys.
        key = next(
            (key for key in jwks.get_signing_keys() if key.key_id == header["kid"]),
            None,
        )
        if key is None:
            raise jwt.InvalidTokenError()
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=audience,
            options={"require": ["sub", "exp", "iss", "aud", "iat"]},
        )
        subject, email = claims.get("sub"), claims.get("email")
        if (
            claims["iss"] not in issuers
            or claims["aud"] != audience
            or claims.get("email_verified") is not True
            or not isinstance(subject, str)
            or not 1 <= len(subject) <= 255
            or not isinstance(email, str)
            or not 1 <= len(email) <= 254
        ):
            raise jwt.InvalidTokenError()
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Google identity verification unavailable") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Google identity could not be verified") from None
    return subject, email.lower()


def identity(payload: GoogleToken) -> tuple[str, str]:
    audience = get_settings().google_server_client_id.strip()
    if not audience:
        raise HTTPException(503, "Google sign-in is not configured")
    return verify_google_token(payload.id_token.get_secret_value(), audience)


@router.post("/link")
def link(
    payload: GoogleToken,
    principal: Principal = Depends(current_principal),
    db: Session = Depends(get_db),
):
    age = (
        datetime.now(UTC).timestamp() - principal.issued_at
        if principal.issued_at is not None
        else float("inf")
    )
    if (
        principal.user is None
        or principal.method != "email_otp"
        or not 0 <= age <= 300
    ):
        raise HTTPException(403, "Sign in again with email OTP before linking")
    subject, email = identity(payload)
    user = db.scalar(
        select(User)
        .where(User.id == principal.user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        user is None
        or not user.is_active
        or user.driver_suspended
        or user.email != email
        or not user.contact_phone
    ):
        raise HTTPException(403, "Google identity cannot be linked to this account")
    if user.google_subject not in (None, subject):
        raise HTTPException(409, "A different Google identity is already linked")
    user.google_subject = subject
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Google identity already linked") from None
    return {"linked": True}


@router.post("/login", response_model=TokenOut)
def login(payload: GoogleLogin, db: Session = Depends(get_db)):
    subject, _ = identity(payload)
    user = db.scalar(select(User).where(User.google_subject == subject))
    if (
        user is None
        or user.role != payload.role
        or not user.is_active
        or user.driver_suspended
        or not user.contact_phone
    ):
        raise HTTPException(403, "Use email OTP to sign in and link Google first")
    return TokenOut(
        access_token=issue_token(user.role, user.id, method="google"),
        user=user_out(user),
    )
