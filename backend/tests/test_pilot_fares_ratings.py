import pytest
from fastapi.testclient import TestClient
from otp_helpers import request_pilot_otp

from app.config import get_settings
from app.main import app

client = TestClient(app)


def customer_headers(phone="9876543290"):
    challenge, code = request_pilot_otp(
        client,
        {"phone": phone, "role": "customer", "display_name": "Pilot User"},
    )
    verified = client.post(
        "/api/v1/auth/otp/verify",
        json={"challenge_id": challenge["challenge_id"], "phone": phone, "otp": code},
    )
    assert verified.status_code == 200
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


def test_vehicle_fares_are_server_authoritative_and_payments_disabled():
    headers = customer_headers()
    estimates = {}
    for category in ("bike", "auto", "car"):
        response = client.post(
            "/api/v1/rides/estimate",
            headers=headers,
            json={"estimated_distance_km": 5, "vehicle_category": category},
        )
        assert response.status_code == 200
        estimates[category] = response.json()["estimated_fare_paise"]
    assert estimates == {"bike": 7000, "auto": 13000, "car": 21000}

    booked = client.post(
        "/api/v1/rides",
        headers=headers,
        json={
            "pickup": "Madurantakam Bus Stand",
            "dropoff": "Railway Station",
            "estimated_distance_km": 5,
            "vehicle_category": "car",
            "estimated_fare_paise": 1,
        },
    )
    assert booked.status_code == 201
    assert booked.json()["estimated_fare_paise"] == estimates["car"]
    assert booked.json()["payment_status"] == "disabled"


@pytest.mark.parametrize(
    ("vehicle", "km", "paise"),
    [
        ("auto", 1.7, 5000),
        ("auto", 1.8, 5000),
        ("auto", 1.9, 5250),
        ("auto", 2.8, 7500),
        ("car", 0.9, 9000),
        ("car", 1.0, 9000),
        ("car", 2.0, 12000),
        ("bike", 0.9, 3000),
        ("bike", 1.0, 3000),
        ("bike", 1.1, 3100),
        ("bike", 2.0, 4000),
    ],
)
def test_pilot_fare_boundary(vehicle, km, paise):
    response = client.post(
        "/api/v1/rides/estimate",
        headers=customer_headers(),
        json={"vehicle_category": vehicle, "estimated_distance_km": km},
    )
    assert response.status_code == 200
    assert response.json()["estimated_fare_paise"] == paise


def test_bike_included_distance_can_be_configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "fare_bike_included_tenths_km", 50)
    response = client.post(
        "/api/v1/rides/estimate",
        headers=customer_headers(),
        json={"vehicle_category": "bike", "estimated_distance_km": 2},
    )
    assert response.status_code == 200
    assert response.json()["estimated_fare_paise"] == 3000


def test_rating_requires_completed_owned_ride():
    headers = customer_headers("9876543291")
    ride = client.post(
        "/api/v1/rides",
        headers=headers,
        json={
            "pickup": "Market Road",
            "dropoff": "Hospital Road",
            "estimated_distance_km": 2,
        },
    ).json()
    response = client.patch(
        f"/api/v1/rides/{ride['id']}/rating",
        headers=headers,
        json={"rating": 5},
    )
    assert response.status_code == 409
    invalid = client.patch(
        f"/api/v1/rides/{ride['id']}/rating",
        headers=headers,
        json={"rating": 6},
    )
    assert invalid.status_code == 422
