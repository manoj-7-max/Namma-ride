from datetime import timedelta
from math import asin, cos, radians, sin, sqrt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import utc_now
from app.config import get_settings
from app.models import DriverLocation, Ride, RideDispatch, RideEvent, User
from app.schemas import DriverLocationOut, DriverOut, RideOut
from app.service_area import pickup_allowed, ride_allowed


def fare_for(distance_tenths_km: int, vehicle_category: str = "auto") -> int:
    """Calculate a distance-only pilot estimate in integer paise."""
    settings = get_settings()
    rules = {
        "auto": (
            settings.fare_auto_base_paise,
            settings.fare_auto_included_tenths_km,
            settings.fare_auto_per_km_paise,
        ),
        "car": (
            settings.fare_car_base_paise,
            settings.fare_car_included_tenths_km,
            settings.fare_car_per_km_paise,
        ),
        "bike": (
            settings.fare_bike_base_paise,
            settings.fare_bike_included_tenths_km,
            settings.fare_bike_per_km_paise,
        ),
    }
    base, included_tenths, per_km = rules[vehicle_category]
    excess_tenths = max(0, distance_tenths_km - included_tenths)
    return base + (excess_tenths * per_km + 5) // 10


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0088
    d_lat, d_lon = radians(lat2 - lat1), radians(lon2 - lon1)
    value = (
        sin(d_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    )
    return 2 * earth_radius_km * asin(sqrt(value))


def current_driver_candidates(
    db: Session, latitude: float, longitude: float, vehicle_category: str = "auto"
):
    settings = get_settings()
    if not pickup_allowed(
        settings.pilot_service_area,
        latitude,
        longitude,
        settings.pilot_return_pickup_area,
    ):
        return []
    cutoff = utc_now() - timedelta(seconds=settings.location_max_age_seconds)
    statement = (
        select(DriverLocation, User)
        .join(User, User.id == DriverLocation.driver_id)
        .where(
            User.driver_approved.is_(True),
            User.vehicle_category == vehicle_category,
            User.is_active.is_(True),
            User.driver_suspended.is_(False),
            DriverLocation.available.is_(True),
            DriverLocation.captured_at >= cutoff,
            DriverLocation.accuracy_m <= settings.location_max_accuracy_m,
        )
    )
    rows = db.execute(statement).all()
    busy_driver_ids = set(
        db.scalars(
            select(Ride.driver_id).where(
                Ride.driver_id.is_not(None),
                Ride.status.in_(["accepted", "arrived", "started"]),
            )
        )
    )
    busy_driver_ids.update(
        db.scalars(
            select(RideDispatch.driver_id).where(
                RideDispatch.status == "offered",
                RideDispatch.expires_at > utc_now(),
            )
        )
    )
    candidates = [
        (
            location,
            user,
            haversine_km(latitude, longitude, location.latitude, location.longitude),
        )
        for location, user in rows
        if user.id not in busy_driver_ids
        and pickup_allowed(
            settings.pilot_service_area,
            location.latitude,
            location.longitude,
            settings.pilot_return_pickup_area,
        )
    ]
    return sorted(
        (
            candidate
            for candidate in candidates
            if candidate[2] <= settings.matching_radius_km
        ),
        key=lambda candidate: candidate[2],
    )


def add_event(db: Session, ride: Ride, event_type: str, detail: str | None = None):
    db.add(RideEvent(ride_id=ride.id, event_type=event_type, detail=detail))


def offer_next_driver(db: Session, ride: Ride) -> RideDispatch | None:
    if ride.vehicle_category == "bike" or not ride_allowed(
        get_settings().pilot_service_area,
        ride.pickup_latitude,
        ride.pickup_longitude,
        ride.dropoff_latitude,
        ride.dropoff_longitude,
        pickup_only=get_settings().pilot_pickup_only,
        return_config=get_settings().pilot_return_pickup_area,
    ):
        ride.status = "no_driver_available"
        add_event(db, ride, "outside_pilot_service_area")
        return None
    if ride.pickup_latitude is None or ride.pickup_longitude is None:
        return None
    already_tried = set(
        db.scalars(
            select(RideDispatch.driver_id).where(RideDispatch.ride_id == ride.id)
        )
    )
    for fix, driver, distance in current_driver_candidates(
        db, ride.pickup_latitude, ride.pickup_longitude, ride.vehicle_category
    ):
        if driver.id in already_tried:
            continue
        # Lock only the selected candidate. Locking the entire fleet makes
        # concurrent bookings see no available drivers. Recheck after locking.
        locked = db.scalar(
            select(User.id)
            .join(DriverLocation, DriverLocation.driver_id == User.id)
            .where(
                User.id == driver.id,
                User.driver_approved,
                User.vehicle_category == ride.vehicle_category,
                User.is_active,
                ~User.driver_suspended,
                DriverLocation.available,
                DriverLocation.updated_at == fix.updated_at,
                DriverLocation.captured_at == fix.captured_at,
            )
            .with_for_update(skip_locked=True)
        )
        if (
            not locked
            or db.scalar(
                select(RideDispatch.id).where(
                    RideDispatch.driver_id == driver.id,
                    RideDispatch.status == "offered",
                    RideDispatch.expires_at > utc_now(),
                )
            )
            or db.scalar(
                select(Ride.id).where(
                    Ride.driver_id == driver.id,
                    Ride.status.in_(("accepted", "arrived", "started")),
                )
            )
        ):
            continue
        dispatch = RideDispatch(
            ride_id=ride.id,
            driver_id=driver.id,
            status="offered",
            distance_m=round(distance * 1000),
            expires_at=utc_now()
            + timedelta(seconds=get_settings().dispatch_offer_seconds),
        )
        ride.status = "matching"
        db.add(dispatch)
        add_event(
            db, ride, "driver_offered", f"Offer {dispatch.expires_at.isoformat()}"
        )
        return dispatch
    ride.status = "no_driver_available"
    add_event(db, ride, "no_driver_available")
    return None


def expire_and_retry(db: Session, ride: Ride):
    active = db.scalar(
        select(RideDispatch)
        .where(RideDispatch.ride_id == ride.id, RideDispatch.status == "offered")
        .order_by(RideDispatch.id.desc())
    )
    if active and active.expires_at <= utc_now():
        # Serialize retries with acceptance, rejection and cancellation.
        if not db.scalar(
            select(Ride.id)
            .where(Ride.id == ride.id, Ride.status == "matching")
            .with_for_update(skip_locked=True)
        ):
            return
        db.refresh(active)
        if active.status != "offered":
            return
        active.status = "expired"
        add_event(db, ride, "offer_expired")
        offer_next_driver(db, ride)


def ride_out(ride: Ride, *, include_location: bool = True) -> RideOut:
    driver = None
    if ride.driver:
        driver = DriverOut(
            id=ride.driver.id,
            display_name=ride.driver.display_name,
            phone=ride.driver.phone,
            vehicle_number=ride.driver.vehicle_number,
            vehicle_category=ride.driver.vehicle_category,
            approved=ride.driver.driver_approved,
            suspended=ride.driver.driver_suspended,
        )
    visible_location = None
    eta = None
    if (
        include_location
        and ride.driver
        and ride.driver.location
        and ride.status
        in {
            "accepted",
            "arrived",
            "started",
        }
    ):
        location = ride.driver.location
        visible_location = DriverLocationOut(
            latitude=location.latitude,
            longitude=location.longitude,
            accuracy_m=location.accuracy_m,
            captured_at=location.captured_at,
            available=location.available,
            updated_at=location.updated_at,
        )
        if ride.pickup_latitude is not None:
            distance = haversine_km(
                location.latitude,
                location.longitude,
                ride.pickup_latitude,
                ride.pickup_longitude,
            )
            eta = max(1, round(distance / 20 * 60))
    return RideOut(
        id=ride.id,
        pickup=ride.pickup,
        dropoff=ride.dropoff,
        estimated_distance_km=ride.distance_tenths_km / 10,
        estimated_fare_paise=ride.estimated_fare_paise,
        estimated_fare_rupees=ride.estimated_fare_paise / 100,
        vehicle_category=ride.vehicle_category,
        payment_status=ride.payment_status,
        customer_rating=ride.customer_rating,
        customer_feedback=ride.customer_feedback,
        status=ride.status,
        customer_id=ride.customer_id,
        driver=driver,
        cancellation_reason=ride.cancellation_reason,
        created_at=ride.created_at,
        pickup_latitude=ride.pickup_latitude,
        pickup_longitude=ride.pickup_longitude,
        dropoff_latitude=ride.dropoff_latitude,
        dropoff_longitude=ride.dropoff_longitude,
        matching_state=ride.status
        if ride.status in {"matching", "no_driver_available"}
        else None,
        driver_location=visible_location,
        driver_eta_minutes=eta,
    )


def count_role(db: Session, role: str) -> int:
    return (
        db.scalar(select(func.count()).select_from(User).where(User.role == role)) or 0
    )
