from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, require_role, utc_now
from app.config import get_settings
from app.database import get_db
from app.models import DriverLocation, Ride
from app.pilot_pois import merge_places, search_catalog
from app.road_routing import search_places
from app.routers.rides import approved_driver
from app.schemas import (
    DriverLocationOut,
    DriverLocationUpdate,
    NearbyDriverSummary,
    PlaceSearchOut,
)
from app.service_area import pickup_allowed
from app.services import current_driver_candidates

router = APIRouter(prefix="/api/v1", tags=["locations"])


@router.put("/driver/location", response_model=DriverLocationOut)
def update_driver_location(
    payload: DriverLocationUpdate,
    principal: Principal = Depends(approved_driver),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    now = utc_now()
    captured_at = payload.captured_at.replace(tzinfo=None)
    if captured_at < now - timedelta(seconds=settings.location_max_age_seconds):
        raise HTTPException(422, "Location timestamp is stale")
    if captured_at > now + timedelta(seconds=30):
        raise HTTPException(422, "Location timestamp is in the future")
    if payload.accuracy_m > settings.location_max_accuracy_m:
        raise HTTPException(422, "Location accuracy is insufficient")
    available_in_area = payload.available and pickup_allowed(
        settings.pilot_service_area,
        payload.latitude,
        payload.longitude,
        settings.pilot_return_pickup_area,
    )
    location = db.get(DriverLocation, principal.user.id)
    if (
        location
        and available_in_area
        and location.updated_at
        > now - timedelta(seconds=settings.location_min_interval_seconds)
    ):
        raise HTTPException(429, "Location update rate limit exceeded")
    if location is None:
        location = DriverLocation(driver_id=principal.user.id)
        db.add(location)
    location.latitude = payload.latitude
    location.longitude = payload.longitude
    location.accuracy_m = payload.accuracy_m
    location.captured_at = captured_at
    # Keep the latest position for an assigned ride, but do not dispatch outside the pilot.
    location.available = available_in_area
    location.updated_at = now
    db.commit()
    db.refresh(location)
    return location


@router.get("/drivers/nearby", response_model=NearbyDriverSummary)
def nearby_drivers(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    vehicle_category: Literal["auto", "car"] = Query(default="auto"),
    _: Principal = Depends(require_role("customer")),
    db: Session = Depends(get_db),
):
    candidates = current_driver_candidates(db, latitude, longitude, vehicle_category)
    return NearbyDriverSummary(
        available_count=len(candidates),
        nearest_distance_km=round(candidates[0][2], 2) if candidates else None,
        radius_km=get_settings().matching_radius_km,
    )


@router.get("/rides/{ride_id}/driver-location", response_model=DriverLocationOut)
def assigned_driver_location(
    ride_id: int,
    principal: Principal = Depends(require_role("customer")),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id))
    if not ride or ride.customer_id != principal.user.id:
        raise HTTPException(404, "Ride not found")
    if ride.status not in {"accepted", "arrived", "started"} or not ride.driver_id:
        raise HTTPException(403, "Driver tracking is not available for this ride")
    location = db.get(DriverLocation, ride.driver_id)
    if not location:
        raise HTTPException(404, "Driver location is not available")
    return location


@router.get("/places/search", response_model=PlaceSearchOut)
def find_places(
    q: str = Query(min_length=3, max_length=100),
    selection: Literal["pickup", "dropoff"] = "pickup",
    _: Principal = Depends(require_role("customer")),
):
    q = q.strip()
    if len(q) < 3 or any(ord(char) < 32 for char in q):
        raise HTTPException(422, "Enter at least three characters for place search.")
    settings = get_settings()
    allow_outside = settings.pilot_pickup_only and selection == "dropoff"
    local = search_catalog(
        settings.pilot_poi_catalog_json,
        settings.pilot_service_area,
        q,
        allow_outside=allow_outside,
        return_config=settings.pilot_return_pickup_area,
    )
    if len(local) >= 5 or not settings.place_photon_base_url:
        return PlaceSearchOut(places=merge_places(local, []))
    try:
        external = search_places(
            settings.place_photon_base_url,
            settings.pilot_service_area,
            q,
            allow_outside=allow_outside,
            return_config=settings.pilot_return_pickup_area,
        )
    except HTTPException as exc:
        if not local or exc.status_code != 503:
            raise
        external = []
    return PlaceSearchOut(places=merge_places(local, external))
