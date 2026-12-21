"""Optional circular pilot boundary, evaluated by the API rather than the client."""

from __future__ import annotations

from dataclasses import dataclass
from math import asin, cos, isfinite, radians, sin, sqrt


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


def parse_service_area(value: str) -> ServiceArea | None:
    """Blank retains private-test behavior; a nonempty setting must be valid."""
    if not value.strip():
        return None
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


def ride_allowed(
    config: str,
    pickup_latitude: float | None,
    pickup_longitude: float | None,
    dropoff_latitude: float | None,
    dropoff_longitude: float | None,
) -> bool:
    area = parse_service_area(config)
    return area is None or (
        area.contains(pickup_latitude, pickup_longitude)
        and area.contains(dropoff_latitude, dropoff_longitude)
    )
