import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.auth import (
    Principal,
    generate_otp,
    hash_otp,
    issue_token,
    require_role,
    utc_now,
)
from app.config import get_settings
from app.database import get_db
from app.email_delivery import send_sign_in_code
from app.models import (
    OTPChallenge,
    PilotOTPDelivery,
    PilotOTPRecipient,
    RevokedSession,
    User,
)
from app.pilot_otp import encrypt_otp
from app.schemas import OTPRequest, OTPVerify, TokenOut, UserOut, normalize_phone

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        phone=user.phone,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        driver_approved=user.driver_approved,
        vehicle_number=user.vehicle_number,
        vehicle_category=user.vehicle_category,
        is_active=user.is_active,
        driver_suspended=user.driver_suspended,
        google_linked=user.google_subject is not None,
    )


class EmailOTPRequest(BaseModel):
    email: EmailStr
    role: Literal["customer", "driver"]
    display_name: str = Field(min_length=2, max_length=100)
    vehicle_number: str | None = Field(default=None, min_length=4, max_length=20)
    contact_phone: str | None = Field(default=None, max_length=32)

    @field_validator("contact_phone")
    @classmethod
    def validate_contact_phone(cls, value):
        return normalize_phone(value) if value is not None else None


class EmailOTPVerify(BaseModel):
    email: EmailStr
    challenge_id: int
    otp: str = Field(pattern=r"^\d{6}$")


class ReturningEmailOTPRequest(BaseModel):
    email: EmailStr
    role: Literal["customer", "driver"]


@router.post("/logout", status_code=204)
def logout(
    principal: Principal = Depends(require_role("customer", "driver")),
    db: Session = Depends(get_db),
):
    db.scalar(select(User.id).where(User.id == principal.user.id).with_for_update())
    db.execute(delete(RevokedSession).where(RevokedSession.expires_at <= utc_now()))
    if not db.get(RevokedSession, principal.digest):
        db.add(
            RevokedSession(
                digest=principal.digest,
                expires_at=datetime.fromtimestamp(principal.expires_at, UTC).replace(
                    tzinfo=None
                ),
            )
        )
    if principal.role == "driver" and principal.user.location:
        principal.user.location.available = False
    db.commit()


@router.get("/session", response_model=UserOut)
def read_session(
    principal: Principal = Depends(require_role("customer", "driver")),
):
    if principal.user is None:
        raise HTTPException(401, "Invalid session")
    return user_out(principal.user)


@router.post("/email/sign-in/request")
def request_returning_email_code(
    payload: ReturningEmailOTPRequest, db: Session = Depends(get_db)
):
    return _request_email_code(payload.email.lower(), payload.role, db)


@router.post("/email/request")
def request_email_code(payload: EmailOTPRequest, db: Session = Depends(get_db)):
    if not payload.display_name or (
        payload.role == "driver" and not payload.vehicle_number
    ):
        raise HTTPException(422, "Complete your profile first")
    return _request_email_code(payload.email.lower(), payload.role, db, payload)


def _request_email_code(
    email: str,
    role: str,
    db: Session,
    profile: EmailOTPRequest | None = None,
):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(73162401)"))
    cutoff = utc_now() - timedelta(minutes=15)
    recent = (
        select(func.count())
        .select_from(OTPChallenge)
        .where(OTPChallenge.email.is_not(None), OTPChallenge.created_at >= cutoff)
    )
    if (
        db.scalar(recent) >= 100
        or db.scalar(recent.where(OTPChallenge.email == email)) >= 3
    ):
        raise HTTPException(429, "Too many email code requests")
    db.execute(
        update(OTPChallenge)
        .where(OTPChallenge.email == email, OTPChallenge.consumed_at.is_(None))
        .values(consumed_at=utc_now())
    )
    code = generate_otp()
    challenge = OTPChallenge(
        email=email,
        role=role,
        display_name=profile.display_name if profile else None,
        vehicle_number=profile.vehicle_number if profile else None,
        contact_phone=profile.contact_phone if profile else None,
        code_hash=hash_otp(f"email:{email}", code),
        expires_at=utc_now() + timedelta(minutes=5),
    )
    db.add(challenge)
    db.flush()
    challenge_id = challenge.id
    db.commit()
    try:
        send_sign_in_code(recipient=email, code=code)
    except (OSError, RuntimeError):
        raise HTTPException(503, "Email delivery unavailable") from None
    return {"challenge_id": challenge_id, "expires_in_seconds": 300}


@router.post("/email/verify", response_model=TokenOut)
def verify_email_code(payload: EmailOTPVerify, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(73162401)"))
    challenge = db.scalar(
        select(OTPChallenge)
        .where(OTPChallenge.id == payload.challenge_id, OTPChallenge.email == email)
        .with_for_update()
    )
    if not challenge or challenge.consumed_at or challenge.expires_at <= utc_now():
        raise HTTPException(400, "Invalid or expired code")
    if challenge.attempts >= 5:
        raise HTTPException(429, "Too many attempts")
    if not hmac.compare_digest(
        challenge.code_hash, hash_otp(f"email:{email}", payload.otp)
    ):
        challenge.attempts += 1
        db.commit()
        raise HTTPException(400, "Invalid or expired code")
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        if challenge.display_name is None:
            raise HTTPException(422, "Create an account to continue")
        if challenge.contact_phone is None:
            raise HTTPException(422, "Contact phone is required for registration")
        if challenge.role == "driver" and not challenge.vehicle_number:
            raise HTTPException(422, "Vehicle number is required for registration")
        user = User(
            email=email,
            contact_phone=challenge.contact_phone,
            role=challenge.role,
            display_name=challenge.display_name,
            vehicle_number=challenge.vehicle_number,
            driver_approved=False,
        )
        db.add(user)
    elif (
        user.role != challenge.role
        or not user.is_active
        or (user.role == "driver" and user.driver_suspended)
    ):
        challenge.consumed_at = utc_now()
        db.commit()
        raise HTTPException(403, "Account unavailable in this app")
    elif user.contact_phone is None and challenge.contact_phone:
        user.contact_phone = challenge.contact_phone
    challenge.consumed_at = utc_now()
    db.commit()
    return TokenOut(
        access_token=issue_token(user.role, user.id, method="email_otp"),
        user=user_out(user),
    )


@router.post("/otp/request")
def request_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    # Applying identical registration fields to new and existing users avoids
    # turning validation differences into a phone-number enumeration oracle.
    if not payload.display_name:
        raise HTTPException(422, "Display name is required")
    if payload.role == "driver" and not payload.vehicle_number:
        raise HTTPException(422, "Vehicle number is required for drivers")
    recent_cutoff = utc_now() - timedelta(seconds=settings.otp_request_window_seconds)
    recent_requests = (
        db.scalar(
            select(func.count())
            .select_from(OTPChallenge)
            .where(
                OTPChallenge.phone == payload.phone,
                OTPChallenge.created_at >= recent_cutoff,
            )
        )
        or 0
    )
    if recent_requests >= settings.otp_request_limit:
        raise HTTPException(429, "Too many OTP requests; try again later")
    existing = db.scalar(select(User).where(User.phone == payload.phone))
    approved_recipient = db.scalar(
        select(PilotOTPRecipient).where(
            PilotOTPRecipient.phone == payload.phone,
            PilotOTPRecipient.active.is_(True),
        )
    )
    eligible = approved_recipient is not None and (
        existing is None or existing.role == payload.role
    )
    db.execute(
        update(OTPChallenge)
        .where(OTPChallenge.phone == payload.phone, OTPChallenge.consumed_at.is_(None))
        .values(consumed_at=utc_now())
    )
    code = generate_otp()
    challenge = OTPChallenge(
        phone=payload.phone,
        role=payload.role,
        display_name=payload.display_name,
        vehicle_number=payload.vehicle_number,
        code_hash=hash_otp(payload.phone, code if eligible else generate_otp()),
        expires_at=utc_now() + timedelta(seconds=settings.otp_ttl_seconds),
    )
    db.add(challenge)
    db.flush()
    db.execute(delete(PilotOTPDelivery).where(PilotOTPDelivery.expires_at <= utc_now()))
    if eligible:
        db.add(
            PilotOTPDelivery(
                challenge_id=challenge.id,
                encrypted_code=encrypt_otp(code),
                expires_at=challenge.expires_at,
            )
        )
    db.commit()
    db.refresh(challenge)
    return {
        "challenge_id": challenge.id,
        "expires_in_seconds": settings.otp_ttl_seconds,
    }


@router.post("/otp/verify", response_model=TokenOut)
def verify_otp(payload: OTPVerify, db: Session = Depends(get_db)):
    challenge = db.get(OTPChallenge, payload.challenge_id)
    if challenge is None or challenge.phone != payload.phone:
        raise HTTPException(400, "Invalid OTP challenge")
    if challenge.consumed_at is not None or challenge.expires_at <= utc_now():
        raise HTTPException(400, "OTP challenge expired or already used")
    if challenge.attempts >= 5:
        raise HTTPException(429, "Too many OTP attempts")
    if not hmac.compare_digest(
        challenge.code_hash, hash_otp(payload.phone, payload.otp)
    ):
        challenge.attempts += 1
        db.commit()
        raise HTTPException(400, "Invalid OTP")
    challenge.consumed_at = utc_now()
    user = db.scalar(select(User).where(User.phone == payload.phone))
    if user is None:
        user = User(
            phone=challenge.phone,
            display_name=challenge.display_name or "Pilot member",
            role=challenge.role,
            vehicle_number=challenge.vehicle_number,
            driver_approved=False,
        )
        db.add(user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=issue_token(user.role, user.id), user=user_out(user))


@router.post("/admin-token", response_model=TokenOut)
def admin_token(x_admin_key: str | None = Header(default=None)):
    expected = get_settings().admin_api_key.get_secret_value()
    if not x_admin_key or not secrets.compare_digest(
        x_admin_key.encode(), expected.encode()
    ):
        raise HTTPException(401, "Invalid admin key")
    return TokenOut(access_token=issue_token("admin"))


@router.post("/pilot-otp-admin-token", response_model=TokenOut)
def pilot_otp_admin_token(x_pilot_otp_admin_key: str | None = Header(default=None)):
    expected = get_settings().pilot_otp_admin_api_key.get_secret_value()
    if not x_pilot_otp_admin_key or not secrets.compare_digest(
        x_pilot_otp_admin_key.encode(), expected.encode()
    ):
        raise HTTPException(401, "Invalid pilot OTP administrator key")
    return TokenOut(
        access_token=issue_token(
            "admin", permissions=("pilot_otp:manage",), ttl_minutes=15
        )
    )
