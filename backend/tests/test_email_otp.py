from fastapi.testclient import TestClient

from app.main import app
from app.routers import auth


def test_email_signup_keeps_driver_unapproved_and_prevents_replay(monkeypatch):
    inbox = {}
    monkeypatch.setattr(
        auth,
        "send_sign_in_code",
        lambda *, recipient, code: inbox.update({recipient: code}),
    )
    client = TestClient(app)
    email = "driver@example.com"
    response = client.post(
        "/api/v1/auth/email/request",
        json={
            "email": email,
            "role": "driver",
            "display_name": "Test driver",
            "vehicle_number": "TN19AB1234",
            "contact_phone": "9876543210",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"challenge_id", "expires_in_seconds"}
    payload = {
        "email": email,
        "otp": inbox[email],
        "challenge_id": response.json()["challenge_id"],
    }
    verified = client.post("/api/v1/auth/email/verify", json=payload)
    assert verified.status_code == 200
    assert verified.json()["user"]["phone"] is None
    assert verified.json()["user"]["driver_approved"] is False
    assert client.post("/api/v1/auth/email/verify", json=payload).status_code == 400


def test_contact_phone_required_only_for_new_email_account(monkeypatch):
    monkeypatch.setattr(auth, "send_sign_in_code", lambda **kwargs: None)
    monkeypatch.setattr(auth, "generate_otp", lambda: "123456")
    client = TestClient(app)
    profile = {
        "email": "customer@example.com",
        "role": "customer",
        "display_name": "Test customer",
    }

    def sign_in(**options):
        result = client.post("/api/v1/auth/email/request", json=profile | options)
        assert result.status_code == 200
        return client.post(
            "/api/v1/auth/email/verify",
            json={
                "email": profile["email"],
                "challenge_id": result.json()["challenge_id"],
                "otp": "123456",
            },
        )

    assert sign_in().status_code == 422
    registered = sign_in(contact_phone="9876543210")
    assert registered.status_code == 200
    returning = sign_in()
    assert returning.status_code == 200
    assert returning.json()["user"]["id"] == registered.json()["user"]["id"]
