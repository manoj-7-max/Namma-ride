from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from test_pilot_hardening import admin_headers, bearer, register

from app.config import get_settings
from app.main import app
from app.service_area import parse_service_area, point_allowed, ride_allowed

client = TestClient(app)
CENTER = "12.68,79.98,5"


def test_service_area_validation_and_geometry():
    area = parse_service_area(CENTER)
    assert area.contains(12.68, 79.98)
    assert area.contains(12.69, 79.99)
    assert not area.contains(13.08, 80.27)
    assert not area.contains(None, 79.98)
    assert not area.contains(float("nan"), 79.98)
    assert parse_service_area("") is None
    assert point_allowed("", None, None)
    assert not ride_allowed(CENTER, 12.68, 79.98, 13.08, 80.27)


@pytest.mark.parametrize(
    "value", ["12,80", "12,80,0", "91,80,5", "12,181,5", "12,80,51", "nan,80,5"]
)
def test_invalid_service_area(value):
    with pytest.raises(ValueError):
        parse_service_area(value)


@pytest.fixture
def boundary(monkeypatch):
    monkeypatch.setattr(get_settings(), "pilot_service_area", CENTER)


def test_service_area_rejects_missing_partial_and_outside_then_accepts_inside(boundary):
    customer = register("customer", "9876543271", "Area Rider")
    headers = bearer(customer)
    payload = {
        "pickup": "Pilot pickup",
        "dropoff": "Pilot dropoff",
        "estimated_distance_km": 3,
    }
    assert (
        client.post("/api/v1/rides", headers=headers, json=payload).status_code == 422
    )
    assert (
        client.post(
            "/api/v1/rides", headers=headers, json={**payload, "pickup_latitude": 12.68}
        ).status_code
        == 422
    )
    coords = {
        "pickup_latitude": 12.68,
        "pickup_longitude": 79.98,
        "dropoff_latitude": 13.08,
        "dropoff_longitude": 80.27,
    }
    assert (
        client.post(
            "/api/v1/rides", headers=headers, json={**payload, **coords}
        ).status_code
        == 422
    )
    coords.update(dropoff_latitude=12.69, dropoff_longitude=79.99)
    response = client.post("/api/v1/rides", headers=headers, json={**payload, **coords})
    assert response.status_code == 201, response.text


def test_outside_driver_is_not_available_and_outside_search_empty(boundary):
    driver = register("driver", "9876543272", "Area Driver", "TN19EF6777")
    admin = admin_headers()
    response = client.patch(
        f"/api/v1/admin/drivers/{driver['user']['id']}/approval",
        headers=admin,
        json={"approved": True, "vehicle_category": "auto", "vehicle_verified": True},
    )
    assert response.status_code == 200, response.text
    response = client.put(
        "/api/v1/driver/location",
        headers=bearer(driver),
        json={
            "latitude": 13.08,
            "longitude": 80.27,
            "accuracy_m": 20,
            "captured_at": datetime.now(UTC).isoformat(),
            "available": True,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["available"] is False
    customer = register("customer", "9876543273", "Search Rider")
    response = client.get(
        "/api/v1/drivers/nearby",
        headers=bearer(customer),
        params={"latitude": 13.08, "longitude": 80.27},
    )
    assert response.status_code == 200
    assert response.json()["available_count"] == 0


def test_driver_leaving_area_cannot_accept_existing_offer(boundary):
    driver = register("driver", "9876543274", "Boundary Driver", "TN19EF6888")
    customer = register("customer", "9876543275", "Boundary Rider")
    dh, ch = bearer(driver), bearer(customer)
    assert (
        client.patch(
            f"/api/v1/admin/drivers/{driver['user']['id']}/approval",
            headers=admin_headers(),
            json={
                "approved": True,
                "vehicle_category": "auto",
                "vehicle_verified": True,
            },
        ).status_code
        == 200
    )

    def update_location(lat, lng):
        return client.put(
            "/api/v1/driver/location",
            headers=dh,
            json={
                "latitude": lat,
                "longitude": lng,
                "accuracy_m": 20,
                "captured_at": datetime.now(UTC).isoformat(),
                "available": True,
            },
        )

    assert update_location(12.68, 79.98).json()["available"] is True
    payload = {
        "pickup": "Pilot pickup",
        "dropoff": "Pilot dropoff",
        "estimated_distance_km": 2,
        "pickup_latitude": 12.68,
        "pickup_longitude": 79.98,
        "dropoff_latitude": 12.69,
        "dropoff_longitude": 79.99,
    }
    ride = client.post("/api/v1/rides", headers=ch, json=payload)
    assert ride.status_code == 201, ride.text
    assert ride.json()["status"] == "matching"
    assert client.get("/api/v1/driver/requests", headers=dh).json()
    outside = update_location(13.08, 80.27)
    assert outside.status_code == 200
    assert outside.json()["available"] is False
    assert client.get("/api/v1/driver/requests", headers=dh).json() == []
    assert (
        client.post(
            f"/api/v1/driver/requests/{ride.json()['id']}/accept",
            headers=dh,
        ).status_code
        == 409
    )
