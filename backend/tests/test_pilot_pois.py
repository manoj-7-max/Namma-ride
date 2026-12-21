import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_pilot_fares_ratings import customer_headers

from app.config import get_settings
from app.main import app
from app.pilot_pois import load_pilot_pois

client = TestClient(app)
ENTRY = {
    "label": "Sample Foundry",
    "latitude": 12.51,
    "longitude": 79.88,
    "aliases": ["மாதிரி தொழிற்சாலை", "Sample Metal Works"],
}


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(
        get_settings(),
        "pilot_poi_catalog_json",
        json.dumps(
            [
                ENTRY,
                {
                    "label": "Sample Foundry South",
                    "latitude": 12.56,
                    "longitude": 79.91,
                },
                {"label": "Sample Foundry Outside", "latitude": 14, "longitude": 81},
                {"label": "Sample Shop", "latitude": 12.52, "longitude": 79.89},
            ]
        ),
    )
    monkeypatch.setattr(get_settings(), "place_photon_base_url", "")


def test_tamil_and_english_aliases_typo_and_pilot_area(catalog):
    headers = customer_headers()
    for query in ("மாதிரி தொழிற்சாலை", "SAMPLE metal", "Sample Foudnry"):
        response = client.get(
            "/api/v1/places/search", params={"q": query}, headers=headers
        )
        assert response.status_code == 200
        assert response.json()["places"][0] == {
            "label": "Sample Foundry",
            "latitude": 12.51,
            "longitude": 79.88,
        }
    response = client.get(
        "/api/v1/places/search", params={"q": "Sample Foundry"}, headers=headers
    )
    assert [p["label"] for p in response.json()["places"]] == [
        "Sample Foundry",
        "Sample Foundry South",
    ]


def test_missing_provider_returns_empty_for_unmatched_search(catalog):
    response = client.get(
        "/api/v1/places/search",
        params={"q": "not a known place"},
        headers=customer_headers(),
    )
    assert response.status_code == 200
    assert response.json() == {"places": []}


def test_provider_outage_preserves_exact_curated_alias(catalog, monkeypatch):
    monkeypatch.setattr(get_settings(), "place_photon_base_url", "http://photon:2322")

    def failed(*args, **kwargs):
        raise HTTPException(503, "Search unavailable")

    monkeypatch.setattr("app.routers.locations.search_places", failed)
    headers = customer_headers()
    response = client.get(
        "/api/v1/places/search", params={"q": "Sample Metal Works"}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["places"][0]["label"] == "Sample Foundry"


def test_provider_merge_deduplicates_alias_at_same_pin(catalog, monkeypatch):
    monkeypatch.setattr(get_settings(), "place_photon_base_url", "http://photon:2322")
    monkeypatch.setattr(
        "app.routers.locations.search_places",
        lambda *args, **kwargs: [
            {
                "label": "Sample Metal Works, Sample Town",
                "latitude": 12.51001,
                "longitude": 79.88,
            },
            {"label": "Sample Metal Works", "latitude": 12.515, "longitude": 79.883},
        ],
    )
    response = client.get(
        "/api/v1/places/search",
        params={"q": "Sample Metal Works"},
        headers=customer_headers(),
    )
    assert response.status_code == 200
    places = response.json()["places"]
    assert [p["label"] for p in places] == ["Sample Foundry", "Sample Metal Works"]


@pytest.mark.parametrize(
    "entry",
    [
        ENTRY | {"latitude": "12.51"},
        ENTRY | {"latitude": True},
        ENTRY | {"longitude": 999},
        ENTRY | {"aliases": ["\u0000foo"]},
        ENTRY | {"aliases": ["alias"] * 9},
        ENTRY | {"extra": "unexpected"},
        ENTRY | {"label": "   "},
    ],
)
def test_catalog_rejects_invalid_places(entry):
    with pytest.raises(ValueError, match="Invalid pilot place catalog"):
        load_pilot_pois(json.dumps([entry]))


def test_catalog_rejects_oversized_or_duplicate_data():
    for payload in ([ENTRY] * 151, [ENTRY, ENTRY]):
        with pytest.raises(ValueError, match="Invalid pilot place catalog"):
            load_pilot_pois(json.dumps(payload))
    with pytest.raises(ValueError, match="64 KiB"):
        load_pilot_pois("[" + " " * 65536 + "]")
