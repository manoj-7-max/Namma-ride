"""Operator-configured road and place providers. No public endpoints or fallbacks."""

import http.client
import json
from dataclasses import dataclass
from math import isfinite
from threading import BoundedSemaphore
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException

from app.service_area import ServiceArea, parse_service_area

MAX_PROVIDER_BYTES = 256 * 1024
PROVIDER_TIMEOUT_SECONDS = 4
PROVIDER_SLOTS = BoundedSemaphore(8)
DEFAULT_SEARCH_AREA = ServiceArea(latitude=12.511, longitude=79.884, radius_km=30)


def validate_provider_base(value: str, internal_host: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    if any(ord(ch) < 33 for ch in value):
        raise ValueError("Invalid mapping provider origin")
    parsed = urlsplit(value)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
        or parsed.scheme != "https"
        and not (parsed.scheme == "http" and parsed.hostname == internal_host)
    ):
        raise ValueError(
            "Use an HTTPS origin or the dedicated internal mapping service"
        )
    # Resolve port syntax during startup validation.
    if parsed.port is not None and parsed.port < 1:
        raise ValueError("Invalid mapping provider port")
    return value


def provider_json(
    base: str, path: str, *, miss_codes: frozenset[str] = frozenset()
) -> dict:
    origin = urlsplit(base)
    factory = (
        http.client.HTTPSConnection
        if origin.scheme == "https"
        else http.client.HTTPConnection
    )
    connection = factory(origin.hostname, origin.port, timeout=PROVIDER_TIMEOUT_SECONDS)
    if not PROVIDER_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Map service is busy. Try again shortly.")
    try:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status not in (200, 400):
            raise ValueError("Bad provider status")
        raw = response.read(MAX_PROVIDER_BYTES + 1)
        if len(raw) > MAX_PROVIDER_BYTES:
            raise ValueError("Provider response too large")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("Invalid provider payload")
        code = result.get("code")
        if response.status == 400 and (
            not isinstance(code, str) or code not in miss_codes
        ):
            raise ValueError("Bad provider request")
        return result
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise HTTPException(
            503, "Map service is unavailable. Try again shortly."
        ) from exc
    finally:
        try:
            connection.close()
        finally:
            PROVIDER_SLOTS.release()


def finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def lat_long(values: object) -> tuple[float, float] | None:
    if not isinstance(values, list) or len(values) != 2:
        return None
    longitude, latitude = values
    if (
        finite_number(latitude)
        and finite_number(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        return latitude, longitude
    return None


@dataclass(frozen=True)
class RoadRoute:
    distance_km: float
    duration_minutes: int | None
    points: list[tuple[float, float]]

    @property
    def distance_tenths(self) -> int:
        return max(1, round(self.distance_km * 10))


def road_route(
    base: str,
    pickup_latitude: float,
    pickup_longitude: float,
    dropoff_latitude: float,
    dropoff_longitude: float,
) -> RoadRoute:
    if not base:
        raise HTTPException(503, "Road estimates are not set up yet.")
    if (pickup_latitude, pickup_longitude) == (dropoff_latitude, dropoff_longitude):
        raise HTTPException(422, "Choose a drop-off different from your pickup.")
    pairs = (
        f"{pickup_longitude:.6f},{pickup_latitude:.6f};"
        f"{dropoff_longitude:.6f},{dropoff_latitude:.6f}"
    )
    misses = frozenset(("NoRoute", "NoSegment"))
    result = provider_json(
        base,
        f"/route/v1/driving/{pairs}?alternatives=false&steps=false"
        "&geometries=geojson&overview=simplified&radiuses=150;150",
        miss_codes=misses,
    )
    if result.get("code") in ("NoRoute", "NoSegment"):
        raise HTTPException(422, "No road route found. Choose points closer to a road.")
    routes = result.get("routes")
    if (
        result.get("code") != "Ok"
        or not isinstance(routes, list)
        or not routes
        or not (isinstance(routes[0], dict))
    ):
        raise HTTPException(503, "Map service is unavailable. Try again shortly.")
    route = routes[0]
    metres = route.get("distance")
    if not finite_number(metres) or metres <= 0:
        raise HTTPException(422, "No road route found. Choose a different drop-off.")
    if metres > 100000:
        raise HTTPException(422, "This road route exceeds the supported 100 km.")
    duration = route.get("duration")
    duration_minutes = (
        max(1, round(duration / 60))
        if finite_number(duration) and 0 < duration <= 43_200
        else None
    )
    geometry = route.get("geometry")
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    points = []
    if isinstance(coordinates, list) and 2 <= len(coordinates) <= 3000:
        points = [
            point for pair in coordinates if (point := lat_long(pair)) is not None
        ]
        if len(points) != len(coordinates):
            points = []
    return RoadRoute(max(0.001, round(metres / 1000, 3)), duration_minutes, points)


def search_places(
    base: str,
    service_area: str,
    query: str,
    *,
    allow_outside: bool = False,
    return_config: str = "",
) -> list[dict]:
    if not base:
        raise HTTPException(
            503, "Place search is not set up. Select a point on the map."
        )
    area = parse_service_area(service_area) or DEFAULT_SEARCH_AREA
    extra = parse_service_area(return_config)
    params = {
        "q": query,
        "limit": 8,
        "lat": area.latitude,
        "lon": area.longitude,
        "countrycode": "IN",
    }
    if not allow_outside:
        bounds = area.search_bounds
        if extra is not None:
            other = extra.search_bounds
            bounds = (
                min(bounds[0], other[0]),
                min(bounds[1], other[1]),
                max(bounds[2], other[2]),
                max(bounds[3], other[3]),
            )
        params["bbox"] = ",".join(f"{value:.6f}" for value in bounds)
    query_string = urlencode(params)
    result = provider_json(base, "/api?" + query_string)
    features = result.get("features")
    if not isinstance(features, list):
        raise HTTPException(
            503, "Place search is unavailable. Select a point on the map."
        )
    places = []
    seen = set()
    for feature in features[:8]:
        if not isinstance(feature, dict):
            continue
        geometry, properties = feature.get("geometry"), feature.get("properties")
        if not isinstance(geometry, dict) or not isinstance(properties, dict):
            continue
        point = lat_long(geometry.get("coordinates"))
        if not point or (
            not allow_outside
            and not area.contains(*point)
            and (extra is None or not extra.contains(*point))
        ):
            continue
        parts = []
        for key in ("name", "street", "city", "district"):
            part = properties.get(key)
            if isinstance(part, str) and part.strip() and part.strip() not in parts:
                parts.append(part.strip())
        label = ", ".join(parts)[:200]
        identity = (*point, label.casefold())
        if len(label) < 3 or identity in seen:
            continue
        seen.add(identity)
        places.append(dict(label=label, latitude=point[0], longitude=point[1]))
        if len(places) == 5:
            break
    return places
