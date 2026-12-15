from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.models import OTPChallenge, User
from app.routers import auth
from conftest import engine


def test_returning_email_otp_and_session(monkeypatch):
    deliveries = {}
    monkeypatch.setattr(
        auth, "send_sign_in_code", lambda **message: deliveries.update(message)
    )
    with Session(engine) as db:
        db.add(
            User(
                email="returning@example.com",
                display_name="Returning rider",
                role="customer",
            )
        )
        db.commit()
    client = TestClient(app)
    missing = client.get("/api/v1/auth/session")
    assert missing.status_code == 401
    sent = client.post(
        "/api/v1/auth/email/sign-in/request",
        json={"email": "returning@example.com", "role": "customer"},
    )
    assert sent.status_code == 200
    challenge_id = sent.json()["challenge_id"]
    payload = {"email": "returning@example.com", "challenge_id": challenge_id}
    code = deliveries["code"]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    assert client.post(
        "/api/v1/auth/email/verify", json={**payload, "otp": wrong}
    ).status_code == 400
    signed = client.post("/api/v1/auth/email/verify", json={**payload, "otp": code})
    assert signed.status_code == 200
    token = signed.json()["access_token"]
    verified = client.get(
        "/api/v1/auth/session", headers={"Authorization": f"Bearer {token}"}
    )
    assert verified.status_code == 200
    assert verified.json()["display_name"] == "Returning rider"
    assert verified.json()["role"] == "customer"
    assert client.post(
        "/api/v1/auth/email/verify", json={**payload, "otp": code}
    ).status_code == 400


def test_returning_request_is_uniform_and_registration_needs_profile(monkeypatch):
    deliveries = {}
    monkeypatch.setattr(
        auth, "send_sign_in_code", lambda **message: deliveries.update(message)
    )
    client = TestClient(app)
    email = "new-returning-flow@example.com"
    sent = client.post(
        "/api/v1/auth/email/sign-in/request",
        json={"email": email, "role": "driver"},
    )
    assert sent.status_code == 200
    challenge_id = sent.json()["challenge_id"]
    code = deliveries["code"]
    refused = client.post(
        "/api/v1/auth/email/verify",
        json={"email": email, "challenge_id": challenge_id, "otp": code},
    )
    assert refused.status_code == 422
    with Session(engine) as db:
        challenge = db.get(OTPChallenge, challenge_id)
        assert challenge is not None
        assert challenge.consumed_at is None
    missing_vehicle = client.post(
        "/api/v1/auth/email/request",
        json={
            "email": email,
            "role": "driver",
            "display_name": "New driver",
            "contact_phone": "9876543210",
        },
    )
    assert missing_vehicle.status_code == 422
