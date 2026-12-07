from fastapi.testclient import TestClient
from otp_helpers import request_pilot_otp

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
    assert estimates["bike"] < estimates["auto"] < estimates["car"]

    booked = client.post(
        "/api/v1/rides",
        headers=headers,
        json={
            "pickup": "Madurantakam Bus Stand",
            "dropoff": "Railway Station",
            "estimated_distance_km": 5,
            "vehicle_category": "car",
        },
    )
    assert booked.status_code == 201
    assert booked.json()["estimated_fare_paise"] == estimates["car"]
    assert booked.json()["payment_status"] == "disabled"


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
