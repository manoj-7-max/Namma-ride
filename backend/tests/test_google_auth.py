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
        == 403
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
        google_auth.jwks,
        "get_signing_keys",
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
