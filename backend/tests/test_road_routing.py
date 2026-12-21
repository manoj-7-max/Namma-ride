from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from test_pilot_fares_ratings import customer_headers

from app.config import get_settings
from app.main import app
from app.road_routing import validate_provider_base

client = TestClient(app)
POINTS = {
    "pickup_latitude": 12.51,
    "pickup_longitude": 79.88,
    "dropoff_latitude": 12.53,
    "dropoff_longitude": 79.91,
}
BOOK = {
    **POINTS,
    "pickup": "Sample pickup",
    "dropoff": "Sample destination",
    "vehicle_category": "auto",
    "estimated_distance_km": 2.8,
    "route_required": True,
    "quoted_fare_rupees": 75,
}


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(get_settings(), "route_osrm_base_url", "http://osrm:5000")
    calls = []
    output = {
        "code": "Ok",
        "routes": [
            {
                "distance": 2800,
                "duration": 335,
                "geometry": {"coordinates": [[79.88, 12.51], [79.91, 12.53]]},
            }
        ],
    }

    def request(base, path, **kwargs):
        calls.append((base, path))
        return output

    monkeypatch.setattr("app.road_routing.provider_json", request)
    return calls, output


def test_quote_uses_road_provider_and_both_bookable_fares(provider):
    calls, _ = provider
    result = client.post(
        "/api/v1/rides/route-quote", json=POINTS, headers=customer_headers()
    )
    assert result.status_code == 200
    assert result.json() == {
        "distance_km": 2.8,
        "duration_minutes": 6,
        "fares": {"auto": 75, "car": 144},
        "route": [[12.51, 79.88], [12.53, 79.91]],
    }
    assert calls[0][1].startswith(
        "/route/v1/driving/79.880000,12.510000;79.910000,12.530000?"
    )


def test_booking_reprices_on_server_and_rejects_stale_quote(provider):
    headers = customer_headers()
    for amendment in ({"estimated_distance_km": 1.5}, {"quoted_fare_rupees": 50}):
        r = client.post("/api/v1/rides", json=BOOK | amendment, headers=headers)
        assert r.status_code == 409
    r = client.post("/api/v1/rides", json=BOOK, headers=headers)
    assert r.status_code == 201
    assert r.json()["estimated_fare_paise"] == 7500


def test_configured_server_never_uses_legacy_caller_distance(provider):
    headers = customer_headers()
    r = client.post(
        "/api/v1/rides",
        json=BOOK | {"route_required": False, "estimated_distance_km": 99},
        headers=headers,
    )
    assert r.status_code == 201
    assert r.json()["estimated_fare_paise"] == 7500
    assert (
        client.post(
            "/api/v1/rides/estimate",
            json={"estimated_distance_km": 99, "vehicle_category": "auto"},
            headers=headers,
        ).status_code
        == 409
    )


def test_defaults_fail_closed_for_new_client(monkeypatch):
    monkeypatch.setattr(get_settings(), "route_osrm_base_url", "")
    headers = customer_headers()
    assert (
        client.post(
            "/api/v1/rides/route-quote", json=POINTS, headers=headers
        ).status_code
        == 503
    )
    assert client.post("/api/v1/rides", json=BOOK, headers=headers).status_code == 503


def test_bike_and_outside_pilot_do_not_call_provider(provider, monkeypatch):
    calls, _ = provider
    monkeypatch.setattr(get_settings(), "pilot_service_area", "12.51,79.88,1")
    headers = customer_headers()
    assert (
        client.post(
            "/api/v1/rides", json=BOOK | {"vehicle_category": "bike"}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/rides/route-quote", json=POINTS, headers=headers
        ).status_code
        == 422
    )
    assert calls == []


def test_missing_route_is_not_estimated(provider):
    _, payload = provider
    payload["code"] = "NoRoute"
    headers = customer_headers()
    assert (
        client.post(
            "/api/v1/rides/route-quote", json=POINTS, headers=headers
        ).status_code
        == 422
    )
    assert client.post("/api/v1/rides", json=BOOK, headers=headers).status_code == 422


def test_place_search_limits_to_local_results_and_translates_coordinates(monkeypatch):
    monkeypatch.setattr(get_settings(), "place_photon_base_url", "http://photon:2322")

    def request(base, path):
        assert parse_qs(urlsplit(path).query)["q"] == ["மதுராந்தகம்"]
        assert base == "http://photon:2322"
        return {
            "features": [
                {
                    "properties": {"name": "Bus Stand", "city": "Madurantakam"},
                    "geometry": {"coordinates": [79.88, 12.51]},
                },
                {
                    "properties": {"name": "Outside service area"},
                    "geometry": {"coordinates": [77.61, 12.97]},
                },
            ]
        }

    monkeypatch.setattr("app.road_routing.provider_json", request)
    r = client.get(
        "/api/v1/places/search", params={"q": "மதுராந்தகம்"}, headers=customer_headers()
    )
    assert r.status_code == 200
    assert r.json() == {
        "places": [
            {
                "label": "Bus Stand, Madurantakam",
                "latitude": 12.51,
                "longitude": 79.88,
            }
        ]
    }


def test_quote_and_search_require_login():
    assert client.post("/api/v1/rides/route-quote", json=POINTS).status_code == 401
    assert client.get("/api/v1/places/search", params={"q": "abc"}).status_code == 401


@pytest.mark.parametrize(
    "value",
    (
        "http://example.com",
        "https://user:pass@example.com",
        "https://example.com/path",
        "https://example.com/?q=1",
        "https://example.com/#fragment",
    ),
)
def test_reject_unsafe_provider_origins(value):
    with pytest.raises(ValueError):
        validate_provider_base(value, "osrm")
