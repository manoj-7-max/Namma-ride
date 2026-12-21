import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from test_pilot_fares_ratings import customer_headers
from test_pilot_hardening import admin_headers, bearer, register

from app.config import get_settings
from app.main import app
from app.road_routing import RoadRoute
from app.service_area import parse_service_area, pickup_allowed

client = TestClient(app)
# Synthetic shapes: no real administrative boundary or live routes.
DISTRICT = '{"type":"Polygon","coordinates":[[[79.8,12.5],[80,12.5],[80,13],[79.8,13],[79.8,12.5]]]}'
RETURN = '{"type":"Polygon","coordinates":[[[79.76,12.5],[79.8,12.5],[79.8,12.6],[79.76,12.6],[79.76,12.5]]]}'
INSIDE = (12.55, 79.81)
RETURN_POINT = (12.55, 79.795)
OUTSIDE = (13.05, 80.25)
OTHER_BORDER_VILLAGE = (12.61, 79.79)


@pytest.fixture
def configured(monkeypatch):
    settings = get_settings()
    for key, value in {
        "pilot_service_area": DISTRICT,
        "pilot_pickup_only": True,
        "pilot_return_pickup_area": RETURN,
        "route_osrm_base_url": "http://osrm:5000",
        "place_photon_base_url": "",
    }.items():
        monkeypatch.setattr(settings, key, value)
    calls = []

    def route(*args):
        calls.append(args)
        return RoadRoute(2.8, 6, [])

    monkeypatch.setattr("app.routers.rides.road_route", route)
    return calls


def coords(start, end):
    return dict(
        pickup_latitude=start[0],
        pickup_longitude=start[1],
        dropoff_latitude=end[0],
        dropoff_longitude=end[1],
    )


@pytest.mark.parametrize(
    "start,end,allowed",
    [
        (INSIDE, OUTSIDE, True),
        (OUTSIDE, INSIDE, False),
        (INSIDE, INSIDE, True),
        (RETURN_POINT, INSIDE, True),
        (RETURN_POINT, OUTSIDE, False),
        (RETURN_POINT, RETURN_POINT, False),
        (OTHER_BORDER_VILLAGE, INSIDE, False),
    ],
)
def test_quotes_and_booking_enforce_same_direction(configured, start, end, allowed):
    headers = customer_headers()
    fields = coords(start, end)
    quote = client.post("/api/v1/rides/route-quote", headers=headers, json=fields)
    booking = client.post(
        "/api/v1/rides",
        headers=headers,
        json={
            **fields,
            "pickup": "Synthetic pickup",
            "dropoff": "Synthetic destination",
            "estimated_distance_km": 2.8,
            "quoted_fare_rupees": 75,
            "route_required": True,
        },
    )
    assert quote.status_code == (200 if allowed else 422), quote.text
    assert booking.status_code == (201 if allowed else 422), booking.text
    assert len(configured) == (2 if allowed else 0)


@pytest.mark.parametrize("start,end", [(RETURN_POINT, INSIDE), (INSIDE, OUTSIDE)])
def test_directional_rides_can_be_dispatched_and_completed(configured, start, end):
    driver = register("driver", "9876543240", "Test Driver", "TN19EF6777")
    driver_id = driver["user"]["id"]
    assert (
        client.patch(
            f"/api/v1/admin/drivers/{driver_id}/approval",
            headers=admin_headers(),
            json={
                "approved": True,
                "vehicle_category": "auto",
                "vehicle_verified": True,
            },
        ).status_code
        == 200
    )

    def set_location(point):
        return client.put(
            "/api/v1/driver/location",
            headers=bearer(driver),
            json={
                "latitude": point[0],
                "longitude": point[1],
                "accuracy_m": 20,
                "captured_at": datetime.now(UTC).isoformat(),
                "available": True,
            },
        )

    assert set_location(start).json()["available"]
    booking = client.post(
        "/api/v1/rides",
        headers=customer_headers(),
        json={
            **coords(start, end),
            "pickup": "Synthetic pickup",
            "dropoff": "Synthetic destination",
            "estimated_distance_km": 2.8,
            "quoted_fare_rupees": 75,
            "route_required": True,
            "vehicle_category": "auto",
        },
    )
    assert booking.status_code == 201, booking.text
    assert booking.json()["status"] == "matching"
    ride_id = booking.json()["id"]
    accepted = client.post(
        f"/api/v1/driver/requests/{ride_id}/accept", headers=bearer(driver)
    )
    assert accepted.status_code == 200, accepted.text
    for state in ("arrived", "started", "completed"):
        if state == "completed" and end == OUTSIDE:
            assert not set_location(end).json()["available"]
        status = client.patch(
            f"/api/v1/rides/{ride_id}/status",
            headers=bearer(driver),
            json={"status": state},
        )
        assert status.status_code == 200, status.text


def test_search_suggests_only_approved_pickups_but_accepts_external_dropoffs(
    configured, monkeypatch
):
    monkeypatch.setattr(
        get_settings(),
        "pilot_poi_catalog_json",
        json.dumps(
            [
                dict(
                    label="Test Place District", latitude=INSIDE[0], longitude=INSIDE[1]
                ),
                dict(
                    label="Test Place Return",
                    latitude=RETURN_POINT[0],
                    longitude=RETURN_POINT[1],
                ),
                dict(
                    label="Test Place Outside",
                    latitude=OUTSIDE[0],
                    longitude=OUTSIDE[1],
                ),
            ]
        ),
    )
    headers = customer_headers()
    for selection, size in [("pickup", 2), ("dropoff", 3)]:
        response = client.get(
            "/api/v1/places/search",
            headers=headers,
            params={
                "q": "Test Place",
                "selection": selection,
            },
        )
        assert response.status_code == 200, response.text
        assert len(response.json()["places"]) == size


def test_polygon_holes_multipolygon_and_boundary():
    area = parse_service_area(
        json.dumps(
            {
                "type": "MultiPolygon",
                "coordinates": [
                    [
                        [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]],
                        [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]],
                    ],
                    [[[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]],
                ],
            }
        )
    )
    assert area.contains(0.5, 0.5)
    assert not area.contains(1.5, 1.5)
    assert area.contains(5.5, 5.5)
    assert area.contains(2, 4)
    assert not pickup_allowed(DISTRICT, *OUTSIDE, RETURN)
    assert pickup_allowed(DISTRICT, *RETURN_POINT, RETURN)


@pytest.mark.parametrize(
    "points",
    [
        [[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]],
        [[0, 0], [1, 0], [1, 1], [0, 1]],
        [[0, 0], [181, 0], [181, 1], [0, 0]],
    ],
)
def test_invalid_polygon_is_rejected(points):
    with pytest.raises(ValueError):
        parse_service_area(json.dumps({"type": "Polygon", "coordinates": [points]}))
