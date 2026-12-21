"""Operator-configured pickup boundary, evaluated by the API."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from math import asin, cos, isfinite, radians, sin, sqrt

from shapely.errors import GEOSException
from shapely.geometry import Point, shape
from shapely.prepared import PreparedGeometry, prep


@dataclass(frozen=True)
class ServiceArea:
    latitude: float
    longitude: float
    radius_km: float

    def contains(self, latitude: float | None, longitude: float | None) -> bool:
        if (
            latitude is None
            or longitude is None
            or not isfinite(latitude)
            or not isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            return False
        d_lat = radians(latitude - self.latitude)
        d_lon = radians(longitude - self.longitude)
        a = (
            sin(d_lat / 2) ** 2
            + cos(radians(self.latitude)) * cos(radians(latitude)) * sin(d_lon / 2) ** 2
        )
        distance = 2 * 6371.0088 * asin(sqrt(min(1.0, max(0.0, a))))
        return distance <= self.radius_km

    @property
    def search_bounds(self) -> tuple[float, float, float, float]:
        lat = self.radius_km / 110
        lon = lat / max(0.01, cos(radians(self.latitude)))
        return (
            max(-180, self.longitude - lon),
            max(-90, self.latitude - lat),
            min(180, self.longitude + lon),
            min(90, self.latitude + lat),
        )


@dataclass(frozen=True)
class PolygonServiceArea:
    latitude: float
    longitude: float
    search_bounds: tuple[float, float, float, float]
    geometry: PreparedGeometry

    def contains(self, latitude: float | None, longitude: float | None) -> bool:
        return valid_point(latitude, longitude) and self.geometry.covers(
            Point(longitude, latitude)
        )


def valid_point(latitude: float | None, longitude: float | None) -> bool:
    return (
        latitude is not None
        and longitude is not None
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def parse_polygon(value: str) -> PolygonServiceArea:
    if len(value.encode()) > 120_000:
        raise ValueError("Pilot boundary exceeds the 120 KB config limit")
    try:
        geometry = json.loads(value)
        if (
            not isinstance(geometry, dict)
            or geometry.get("type") not in ("Polygon", "MultiPolygon")
            or set(geometry) != {"type", "coordinates"}
        ):
            raise ValueError
        multi = geometry["type"] == "MultiPolygon"
        polygons = geometry["coordinates"] if multi else [geometry["coordinates"]]
        if not isinstance(polygons, list) or not polygons:
            raise ValueError
        for poly in polygons:
            if not isinstance(poly, list) or not poly:
                raise ValueError
            for ring in poly:
                if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                    raise ValueError
                for point in ring:
                    if (
                        not isinstance(point, list)
                        or len(point) != 2
                        or any(type(v) not in (int, float) for v in point)
                        or not valid_point(point[1], point[0])
                    ):
                        raise ValueError
        boundary = shape(geometry)
        if (
            boundary.is_empty
            or not boundary.is_valid
            or boundary.bounds[2] - boundary.bounds[0] >= 180
        ):
            raise ValueError
        center = boundary.representative_point()
        return PolygonServiceArea(center.y, center.x, boundary.bounds, prep(boundary))
    except (ValueError, TypeError, RecursionError, GEOSException):
        raise ValueError(
            "PILOT_SERVICE_AREA must be a valid WGS84 Polygon or MultiPolygon"
        ) from None


@lru_cache(maxsize=8)
def parse_service_area(value: str) -> ServiceArea | PolygonServiceArea | None:
    """Blank retains private-test behavior; a nonempty setting must be valid."""
    value = value.strip()
    if not value:
        return None
    if value.startswith("{"):
        return parse_polygon(value)
    try:
        latitude, longitude, radius = (float(part.strip()) for part in value.split(","))
    except ValueError:
        raise ValueError(
            "Use latitude,longitude,radius_km for PILOT_SERVICE_AREA"
        ) from None
    if not (
        -90 <= latitude <= 90
        and -180 <= longitude <= 180
        and 0 < radius <= 50
        and all(isfinite(v) for v in (latitude, longitude, radius))
    ):
        raise ValueError(
            "PILOT_SERVICE_AREA requires valid coordinates and radius 0–50 km"
        )
    return ServiceArea(latitude, longitude, radius)


def point_allowed(config: str, latitude: float | None, longitude: float | None) -> bool:
    area = parse_service_area(config)
    return area is None or area.contains(latitude, longitude)


def pickup_allowed(
    config: str,
    latitude: float | None,
    longitude: float | None,
    return_config: str = "",
) -> bool:
    if point_allowed(config, latitude, longitude):
        return True
    extra = parse_service_area(return_config)
    return extra is not None and extra.contains(latitude, longitude)


def ride_allowed(
    config: str,
    pickup_latitude: float | None,
    pickup_longitude: float | None,
    dropoff_latitude: float | None,
    dropoff_longitude: float | None,
    *,
    pickup_only: bool = False,
    return_config: str = "",
) -> bool:
    area = parse_service_area(config)
    if area is None:
        return True
    if area.contains(pickup_latitude, pickup_longitude):
        if pickup_only:
            return valid_point(dropoff_latitude, dropoff_longitude)
        return area.contains(dropoff_latitude, dropoff_longitude)
    extra = parse_service_area(return_config) if pickup_only else None
    return (
        extra is not None
        and extra.contains(pickup_latitude, pickup_longitude)
        and area.contains(dropoff_latitude, dropoff_longitude)
    )
