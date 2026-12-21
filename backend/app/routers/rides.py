from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import Principal, require_role, utc_now
from app.config import get_settings
from app.database import get_db
from app.models import DriverLocation, Ride, RideDispatch, RideRejection, User
from app.road_routing import road_route
from app.schemas import (
    FareEstimateOut,
    FareEstimateRequest,
    RideCreate,
    RideOut,
    RideRatingUpdate,
    RideStatusUpdate,
    RoadRouteQuoteOut,
    RoadRouteQuoteRequest,
)
from app.service_area import pickup_allowed, ride_allowed
from app.services import (
    add_event,
    expire_and_retry,
    fare_for,
    offer_next_driver,
    ride_out,
)

router = APIRouter(prefix="/api/v1", tags=["rides"])


def in_pilot_area(ride: Ride | RideCreate) -> bool:
    settings = get_settings()
    return ride.vehicle_category != "bike" and ride_allowed(
        settings.pilot_service_area,
        ride.pickup_latitude,
        ride.pickup_longitude,
        ride.dropoff_latitude,
        ride.dropoff_longitude,
        pickup_only=settings.pilot_pickup_only,
        return_config=settings.pilot_return_pickup_area,
    )


def area_message() -> str:
    if get_settings().pilot_return_pickup_area:
        return "Choose a pickup in the service district, or an approved return pickup ending inside it."
    return (
        "Pickup must be inside the service area; select a valid drop-off."
        if get_settings().pilot_pickup_only
        else "Pickup and drop-off must be inside the pilot service area"
    )


def driver_in_pilot_area(db: Session, driver_id: int) -> bool:
    settings = get_settings()
    if not settings.pilot_service_area:
        return True
    location = db.get(DriverLocation, driver_id)
    return bool(
        location
        and location.available
        and location.captured_at
        >= utc_now() - timedelta(seconds=settings.location_max_age_seconds)
        and location.accuracy_m <= settings.location_max_accuracy_m
        and pickup_allowed(
            settings.pilot_service_area,
            location.latitude,
            location.longitude,
            settings.pilot_return_pickup_area,
        )
    )


@router.post("/rides/estimate", response_model=FareEstimateOut)
def estimate_fare(
    payload: FareEstimateRequest,
    _: Principal = Depends(require_role("customer")),
):
    if get_settings().route_osrm_base_url:
        raise HTTPException(409, "Use a map route for a fare estimate.")
    distance = round(payload.estimated_distance_km * 10)
    fare = fare_for(distance, payload.vehicle_category)
    return FareEstimateOut(
        vehicle_category=payload.vehicle_category,
        estimated_distance_km=distance / 10,
        estimated_fare_paise=fare,
        estimated_fare_rupees=fare / 100,
    )


@router.post("/rides/route-quote", response_model=RoadRouteQuoteOut)
def quote_road_route(
    payload: RoadRouteQuoteRequest,
    _: Principal = Depends(require_role("customer")),
):
    settings = get_settings()
    points = (
        payload.pickup_latitude,
        payload.pickup_longitude,
        payload.dropoff_latitude,
        payload.dropoff_longitude,
    )
    if not ride_allowed(
        settings.pilot_service_area,
        *points,
        pickup_only=settings.pilot_pickup_only,
        return_config=settings.pilot_return_pickup_area,
    ):
        raise HTTPException(422, area_message())
    route = road_route(settings.route_osrm_base_url, *points)
    return RoadRouteQuoteOut(
        distance_km=route.distance_km,
        duration_minutes=route.duration_minutes,
        fares={
            category: fare_for(route.distance_tenths, category) / 100
            for category in ("auto", "car")
        },
        route=route.points,
    )


def approved_driver(
    principal: Principal = Depends(require_role("driver")),
) -> Principal:
    if (
        not principal.user
        or not principal.user.driver_approved
        or principal.user.vehicle_category not in {"auto", "car"}
    ):
        raise HTTPException(
            403, "Driver approval and verified vehicle category are required"
        )
    return principal


@router.post("/rides", response_model=RideOut, status_code=201)
def create_ride(
    payload: RideCreate,
    principal: Principal = Depends(require_role("customer")),
    db: Session = Depends(get_db),
):
    if payload.vehicle_category == "bike":
        raise HTTPException(422, "Bike booking is disabled")
    if not in_pilot_area(payload):
        raise HTTPException(422, area_message())
    settings = get_settings()
    if settings.route_osrm_base_url or payload.route_required:
        points = (
            payload.pickup_latitude,
            payload.pickup_longitude,
            payload.dropoff_latitude,
            payload.dropoff_longitude,
        )
        if any(point is None for point in points):
            raise HTTPException(422, "Select both pickup and drop-off on the map.")
        # Resolve the route before taking the booking row lock.
        route = road_route(settings.route_osrm_base_url, *points)
        distance = route.distance_tenths
        fare = fare_for(distance, payload.vehicle_category)
        if payload.route_required and (
            route.distance_km != payload.estimated_distance_km
            or payload.quoted_fare_rupees is not None
            and fare / 100 != payload.quoted_fare_rupees
        ):
            raise HTTPException(409, "The route estimate changed. Review the new fare.")
    else:
        # Backwards compatibility for explicitly unconfigured private-demo servers.
        distance = round(payload.estimated_distance_km * 10)
        fare = fare_for(distance, payload.vehicle_category)
    db.scalar(select(User.id).where(User.id == principal.user.id).with_for_update())
    active_ride = db.scalar(
        select(Ride.id).where(
            Ride.customer_id == principal.user.id,
            Ride.status.in_(
                [
                    "requested",
                    "matching",
                    "no_driver_available",
                    "accepted",
                    "arrived",
                    "started",
                ]
            ),
        )
    )
    if active_ride is not None:
        raise HTTPException(409, "Customer already has an active ride")
    ride = Ride(
        customer_id=principal.user.id,
        pickup=payload.pickup.strip(),
        dropoff=payload.dropoff.strip(),
        pickup_latitude=payload.pickup_latitude,
        pickup_longitude=payload.pickup_longitude,
        dropoff_latitude=payload.dropoff_latitude,
        dropoff_longitude=payload.dropoff_longitude,
        distance_tenths_km=distance,
        estimated_fare_paise=fare,
        vehicle_category=payload.vehicle_category,
        payment_status="disabled",
        status="requested",
    )
    db.add(ride)
    db.flush()
    add_event(db, ride, "ride_requested")
    if payload.pickup_latitude is not None:
        offer_next_driver(db, ride)
    db.commit()
    db.refresh(ride)
    return ride_out(ride)


@router.patch("/rides/{ride_id}/rating", response_model=RideOut)
def rate_ride(
    ride_id: int,
    payload: RideRatingUpdate,
    principal: Principal = Depends(require_role("customer")),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id).with_for_update())
    if ride is None or ride.customer_id != principal.user.id:
        raise HTTPException(404, "Ride not found")
    if ride.status != "completed":
        raise HTTPException(409, "Only completed rides can be rated")
    ride.customer_rating = payload.rating
    ride.customer_feedback = payload.feedback.strip() if payload.feedback else None
    add_event(db, ride, "ride_rated", f"rating={payload.rating}")
    db.commit()
    db.refresh(ride)
    return ride_out(ride)


@router.get("/rides/mine", response_model=list[RideOut])
def my_rides(
    principal: Principal = Depends(require_role("customer", "driver")),
    db: Session = Depends(get_db),
):
    condition = (
        Ride.customer_id == principal.user.id
        if principal.role == "customer"
        else Ride.driver_id == principal.user.id
    )
    matching = db.scalars(
        select(Ride).where(condition, Ride.status == "matching")
    ).all()
    for ride in matching:
        expire_and_retry(db, ride)
    db.commit()
    return [
        ride_out(ride)
        for ride in db.scalars(
            select(Ride).where(condition).order_by(Ride.id.desc())
        ).all()
    ]


@router.get("/rides/{ride_id}", response_model=RideOut)
def get_ride(
    ride_id: int,
    principal: Principal = Depends(require_role("customer", "driver", "admin")),
    db: Session = Depends(get_db),
):
    ride = db.get(Ride, ride_id)
    if ride is None:
        raise HTTPException(404, "Ride not found")
    if principal.role == "customer" and ride.customer_id != principal.user.id:
        raise HTTPException(403, "Ride does not belong to this customer")
    if principal.role == "driver" and ride.driver_id != principal.user.id:
        raise HTTPException(403, "Ride does not belong to this driver")
    return ride_out(ride)


@router.post("/rides/{ride_id}/rematch", response_model=RideOut)
def rematch_ride(
    ride_id: int,
    principal: Principal = Depends(require_role("customer")),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id).with_for_update())
    if not ride or ride.customer_id != principal.user.id:
        raise HTTPException(404, "Ride not found")
    if not in_pilot_area(ride):
        raise HTTPException(422, "Ride is outside the pilot service area")
    if ride.status != "no_driver_available":
        raise HTTPException(409, "Ride is not waiting for rematch")
    offer_next_driver(db, ride)
    db.commit()
    db.refresh(ride)
    return ride_out(ride)


@router.get("/driver/requests", response_model=list[RideOut])
def ride_requests(
    principal: Principal = Depends(approved_driver), db: Session = Depends(get_db)
):
    if not driver_in_pilot_area(db, principal.user.id):
        return []
    for ride in db.scalars(select(Ride).where(Ride.status == "matching")).all():
        expire_and_retry(db, ride)
    db.commit()
    rejected = select(RideRejection.ride_id).where(
        RideRejection.driver_id == principal.user.id
    )
    rides = db.scalars(
        select(Ride)
        .where(
            Ride.status == "requested",
            Ride.vehicle_category == principal.user.vehicle_category,
            Ride.driver_id.is_(None),
            Ride.id.not_in(rejected),
        )
        .order_by(Ride.id)
    ).all()
    offered_ids = select(RideDispatch.ride_id).where(
        RideDispatch.driver_id == principal.user.id,
        RideDispatch.status == "offered",
        RideDispatch.expires_at > utc_now(),
    )
    offered = db.scalars(
        select(Ride).where(
            Ride.id.in_(offered_ids),
            Ride.vehicle_category == principal.user.vehicle_category,
        )
    ).all()
    return [ride_out(ride) for ride in [*offered, *rides] if in_pilot_area(ride)]


@router.post("/driver/requests/{ride_id}/accept", response_model=RideOut)
def accept_ride(
    ride_id: int,
    principal: Principal = Depends(approved_driver),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id).with_for_update())
    if (
        not ride
        or ride.driver_id is not None
        or ride.status
        not in {
            "requested",
            "matching",
        }
    ):
        raise HTTPException(409, "Ride is no longer available")
    if not in_pilot_area(ride) or not driver_in_pilot_area(db, principal.user.id):
        raise HTTPException(
            409, "Ride or driver is outside the active pilot service area"
        )
    dispatch = db.scalar(
        select(RideDispatch)
        .where(
            RideDispatch.ride_id == ride_id,
            RideDispatch.driver_id == principal.user.id,
            RideDispatch.status == "offered",
        )
        .with_for_update()
    )
    if ride.status == "matching" and (
        dispatch is None or dispatch.expires_at <= utc_now()
    ):
        raise HTTPException(409, "Dispatch offer expired or was not assigned to driver")
    # A ride lock alone cannot protect one driver claiming two different rides.
    driver = db.scalar(
        select(User)
        .where(User.id == principal.user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        not driver.driver_approved
        or not driver.is_active
        or driver.driver_suspended
        or driver.vehicle_category != ride.vehicle_category
    ):
        raise HTTPException(409, "Driver vehicle category does not match this booking")
    if db.scalar(
        select(Ride.id).where(
            Ride.driver_id == principal.user.id,
            Ride.status.in_(("accepted", "arrived", "started")),
        )
    ):
        raise HTTPException(409, "Driver already has an active ride")
    ride.driver_id = principal.user.id
    ride.status = "accepted"
    if dispatch:
        dispatch.status = "accepted"
    db.execute(
        update(RideDispatch)
        .where(RideDispatch.ride_id == ride_id, RideDispatch.status == "offered")
        .values(status="expired")
    )
    if dispatch:
        dispatch.status = "accepted"
    add_event(db, ride, "ride_accepted")
    db.commit()
    return ride_out(db.get(Ride, ride_id))


@router.post("/driver/requests/{ride_id}/reject", status_code=204)
def reject_ride(
    ride_id: int,
    principal: Principal = Depends(approved_driver),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id).with_for_update())
    if ride is None or ride.status not in {"requested", "matching"}:
        raise HTTPException(409, "Ride is no longer available")
    dispatch = db.scalar(
        select(RideDispatch).where(
            RideDispatch.ride_id == ride_id,
            RideDispatch.driver_id == principal.user.id,
            RideDispatch.status == "offered",
        )
    )
    if ride.status == "matching" and dispatch is None:
        raise HTTPException(403, "Ride offer is not assigned to this driver")
    if dispatch:
        dispatch.status = "rejected"
        add_event(db, ride, "driver_rejected")
    db.add(RideRejection(ride_id=ride_id, driver_id=principal.user.id))
    try:
        db.flush()
        if dispatch:
            offer_next_driver(db, ride)
        db.commit()
    except IntegrityError:
        db.rollback()
        return None

    return None


@router.patch("/rides/{ride_id}/status", response_model=RideOut)
def update_status(
    ride_id: int,
    payload: RideStatusUpdate,
    principal: Principal = Depends(require_role("customer", "driver", "admin")),
    db: Session = Depends(get_db),
):
    ride = db.scalar(select(Ride).where(Ride.id == ride_id).with_for_update())
    if ride is None:
        raise HTTPException(404, "Ride not found")
    if payload.status == "cancelled":
        customer_allowed = (
            principal.role == "customer"
            and ride.customer_id == principal.user.id
            and ride.status
            in {"requested", "matching", "no_driver_available", "accepted"}
        )
        driver_allowed = (
            principal.role == "driver"
            and ride.driver_id == principal.user.id
            and ride.status in {"accepted", "arrived"}
        )
        if not (
            customer_allowed or driver_allowed or principal.role == "admin"
        ) or ride.status in {"completed", "cancelled"}:
            raise HTTPException(409, "Ride cannot be cancelled in its current state")
        db.execute(
            update(RideDispatch)
            .where(RideDispatch.ride_id == ride.id, RideDispatch.status == "offered")
            .values(status="expired")
        )
        ride.status = "cancelled"
        ride.cancellation_reason = payload.cancellation_reason or "Cancelled by user"
    else:
        if (
            principal.role != "driver"
            or ride.driver_id != principal.user.id
            or not principal.user.driver_approved
        ):
            raise HTTPException(
                403, "Only the approved assigned driver can advance this ride"
            )
        transitions = {
            "accepted": "arrived",
            "arrived": "started",
            "started": "completed",
        }
        if transitions.get(ride.status) != payload.status:
            raise HTTPException(409, "Invalid ride status transition")
        ride.status = payload.status
    add_event(db, ride, f"ride_{ride.status}", ride.cancellation_reason)
    db.commit()
    db.refresh(ride)
    return ride_out(ride)
