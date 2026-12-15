from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from conftest import engine
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import issue_token
from app.config import get_settings
from app.google_request_limits import GoogleRequestLimits
from app.main import app
from app.models import User
from app.routers import google_auth

client = TestClient(app)
token = {"id_token": "example-id-token-value"}


@pytest.fixture
def account(monkeypatch):
    monkeypatch.setattr(get_settings(), "google_server_client_id", "configured-client")
    monkeypatch.setattr(
        google_auth,
        "verify_google_token",
        lambda token, aud: ("subject-123", "signed-in@example.com"),
    )
    with Session(engine) as db:
        user = User(
            email="signed-in@example.com",
            contact_phone="+919876543211",
            display_name="Test driver",
            role="driver",
            vehicle_number="TN19AB1234",
        )
        db.add(user)
        db.commit()
        return user.id


def authorization(user_id, method=None):
    return {"Authorization": f"Bearer {issue_token('driver', user_id, method=method)}"}


def test_first_link_requires_otp_and_no_email_auto_link(account):
    payload = {**token, "role": "driver"}
    assert client.post("/api/v1/auth/google/login", json=payload).status_code == 403
    assert client.post("/api/v1/auth/google/link", json=token).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/google/link",
            json=token,
            headers=authorization(account, "google"),
        ).status_code
        == 401
    )
    assert client.post(
        "/api/v1/auth/google/link",
        json=token,
        headers=authorization(account, "email_otp"),
    ).json() == {"linked": True}
    response = client.post("/api/v1/auth/google/login", json=payload)
    assert response.status_code == 200
    assert response.json()["user"]["driver_approved"] is False
    assert (
        client.post(
            "/api/v1/auth/google/login", json={**token, "role": "customer"}
        ).status_code
        == 403
    )
    with Session(engine) as db:
        db.get(User, account).driver_suspended = True
        db.commit()
    assert client.post("/api/v1/auth/google/login", json=payload).status_code == 403


def test_unconfigured_and_email_mismatch(account, monkeypatch):
    monkeypatch.setattr(get_settings(), "google_server_client_id", "")
    assert (
        client.post("/api/v1/auth/google/login", json={**token, "role": "driver"})
        .status_code
        == 503
    )
    monkeypatch.setattr(get_settings(), "google_server_client_id", "configured-client")
    monkeypatch.setattr(
        google_auth,
        "verify_google_token",
        lambda token, aud: ("other-subject", "different@example.com"),
    )
    assert (
        client.post(
            "/api/v1/auth/google/link",
            json=token,
            headers=authorization(account, "email_otp"),
        ).status_code
        == 403
    )


def test_verifier_requires_signature_audience_issuer_expiry_and_verified_email(monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        google_auth,
        "google_signing_keys",
        lambda: [SimpleNamespace(key_id="test-key", key=private.public_key())],
    )
    now = datetime.now(UTC)
    claims = {
        "aud": "configured-client",
        "iss": "https://accounts.google.com",
        "sub": "subject-123",
        "iat": now,
        "exp": now + timedelta(minutes=2),
        "email": "SIGNed-in@example.com",
        "email_verified": True,
    }

    def signed(payload, signing_key=private):
        return jwt.encode(
            payload, signing_key, algorithm="RS256", headers={"kid": "test-key"}
        )

    assert google_auth.verify_google_token(signed(claims), claims["aud"]) == (
        "subject-123",
        "signed-in@example.com",
    )
    invalid = [
        signed(claims, other),
        signed({**claims, "aud": "different-client"}),
        signed({**claims, "iss": "https://not-google.example"}),
        signed({**claims, "exp": now - timedelta(seconds=1)}),
        signed({**claims, "email_verified": False}),
    ]
    for candidate in invalid:
        with pytest.raises(HTTPException) as exc:
            google_auth.verify_google_token(candidate, claims["aud"])
        assert exc.value.status_code == 401


def test_google_sessions_are_revoked_without_changing_email_otp(account, monkeypatch):
    payload = {**token, "role": "driver"}
    link = "/api/v1/auth/google/link"
    login = "/api/v1/auth/google/login"
    unlink = "/api/v1/auth/google/unlink"
    protected = "/api/v1/rides/mine"
    otp = authorization(account, "email_otp")
    assert client.post(link, json=token, headers=otp).status_code == 200

    def headers_for_google():
        result = client.post(login, json=payload)
        assert result.status_code == 200
        return {"Authorization": f"Bearer {result.json()['access_token']}"}

    old = headers_for_google()
    assert client.get(protected, headers=old).status_code == 200
    assert client.post(unlink, headers=old).status_code == 403
    assert client.post(link, json=token, headers=old).status_code == 403
    settings = get_settings()
    monkeypatch.setattr(settings, "google_server_client_id", "")
    assert client.get(protected, headers=old).status_code == 401
    assert client.get(protected, headers=otp).status_code == 200

    monkeypatch.setattr(settings, "google_session_generation", "2")
    monkeypatch.setattr(settings, "google_server_client_id", "configured-client")
    assert client.get(protected, headers=old).status_code == 401
    before_unlink = headers_for_google()
    assert client.post(unlink, headers=otp).json() == {"linked": False}
    assert client.get(protected, headers=before_unlink).status_code == 401
    assert client.post(link, json=token, headers=otp).status_code == 200
    assert client.get(protected, headers=before_unlink).status_code == 401
    assert client.get(protected, headers=headers_for_google()).status_code == 200


def test_google_key_lookup_short_circuits_concurrent_and_failed_refresh(monkeypatch):
    calls = []

    def unavailable():
        calls.append(1)
        raise jwt.PyJWKClientConnectionError("mock")

    monkeypatch.setattr(google_auth.jwks, "get_signing_keys", unavailable)
    monkeypatch.setattr(google_auth, "_jwks_cache", (0, []))
    monkeypatch.setattr(google_auth, "_jwks_retry_at", 0)
    with google_auth._jwks_lock:
        with pytest.raises(jwt.PyJWKClientConnectionError):
            google_auth.google_signing_keys()
    assert not calls
    for _ in range(2):
        with pytest.raises(jwt.PyJWKClientConnectionError):
            google_auth.google_signing_keys()
    assert len(calls) == 1


def test_google_exchange_body_and_rate_limits_before_verification():
    dedicated = TestClient(app, client=("198.51.100.31", 50000))
    oversized = dedicated.post(
        "/api/v1/auth/google/login",
        content=b"x" * (12 * 1024 + 1),
    )
    assert oversized.status_code == 413

    limiter = GoogleRequestLimits(app)
    for _ in range(24):
        assert limiter.admit("test-source", 100)
    assert not limiter.admit("test-source", 100)
    assert limiter.admit("other-source", 100)
    assert limiter.admit("test-source", 161)
