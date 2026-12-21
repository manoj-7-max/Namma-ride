from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth import Principal, require_permission, require_role, utc_now
from app.config import get_settings
from app.database import get_db
from app.models import (
    AuditLog,
    DriverLocation,
    OTPChallenge,
    PilotOTPDelivery,
    PilotOTPRecipient,
    Ride,
    RideDispatch,
    RideEvent,
    User,
)
from app.pilot_otp import decrypt_otp
from app.schemas import (
    ActiveUpdate,
    ApprovalUpdate,
    CustomerOut,
    DriverOut,
    PilotOTPRecipientUpdate,
    PilotOTPRetrieve,
    RideOut,
    SuspensionUpdate,
)
from app.services import count_role, ride_out

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def audit(
    db: Session,
    action: str,
    target_type: str,
    target_id: int | None,
    detail: str | None = None,
):
    db.add(
        AuditLog(
            actor_role="admin",
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
        )
    )


@router.put("/pilot-otp/recipients")
def set_pilot_otp_recipient(
    payload: PilotOTPRecipientUpdate,
    _: Principal = Depends(require_permission("pilot_otp:manage")),
    db: Session = Depends(get_db),
):
    recipient = db.scalar(
        select(PilotOTPRecipient).where(PilotOTPRecipient.phone == payload.phone)
    )
    if recipient is None:
        recipient = PilotOTPRecipient(phone=payload.phone, active=payload.active)
        db.add(recipient)
        db.flush()
    else:
        recipient.active = payload.active
    db.add(
        AuditLog(
            actor_role="pilot_otp_admin",
            action="pilot_otp.recipient_changed",
            target_type="pilot_otp_recipient",
            target_id=recipient.id,
            detail="active" if payload.active else "inactive",
        )
    )
    db.commit()
    return {"approved": recipient.active}


@router.post("/pilot-otp/challenges/{challenge_id}/retrieve")
def retrieve_pilot_otp(
    challenge_id: int,
    payload: PilotOTPRetrieve,
    response: Response,
    _: Principal = Depends(require_permission("pilot_otp:manage")),
    db: Session = Depends(get_db),
):
    now = utc_now()
    db.execute(delete(PilotOTPDelivery).where(PilotOTPDelivery.expires_at <= now))
    delivery = db.scalar(
        select(PilotOTPDelivery)
        .join(OTPChallenge, OTPChallenge.id == PilotOTPDelivery.challenge_id)
        .join(PilotOTPRecipient, PilotOTPRecipient.phone == OTPChallenge.phone)
        .where(
            PilotOTPDelivery.challenge_id == challenge_id,
            OTPChallenge.phone == payload.phone,
            OTPChallenge.consumed_at.is_(None),
            PilotOTPRecipient.active.is_(True),
            PilotOTPDelivery.retrieved_at.is_(None),
            PilotOTPDelivery.expires_at > now,
        )
        .with_for_update()
    )
    if delivery is None:
        db.commit()
        raise HTTPException(404, "Active pilot OTP delivery not found")
    try:
        code = decrypt_otp(delivery.encrypted_code)
    except ValueError:
        db.rollback()
        raise HTTPException(500, "Pilot OTP delivery unavailable") from None
    delivery.retrieved_at = now
    db.add(
        AuditLog(
            actor_role="pilot_otp_admin",
            action="pilot_otp.retrieved",
            target_type="otp_challenge",
            target_id=challenge_id,
            detail=None,
        )
    )
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"otp": code, "expires_at": delivery.expires_at}


@router.get("/summary")
def summary(
    _: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    return {
        "customers": count_role(db, "customer"),
        "drivers": count_role(db, "driver"),
        "pending_drivers": db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == "driver", User.driver_approved.is_(False))
        )
        or 0,
        "rides": db.scalar(select(func.count()).select_from(Ride)) or 0,
        "online_drivers": db.scalar(
            select(func.count())
            .select_from(DriverLocation)
            .where(
                DriverLocation.available.is_(True),
                DriverLocation.captured_at
                >= utc_now()
                - timedelta(seconds=get_settings().location_max_age_seconds),
            )
        )
        or 0,
        "active_rides": db.scalar(
            select(func.count())
            .select_from(Ride)
            .where(Ride.status.in_(["matching", "accepted", "arrived", "started"]))
        )
        or 0,
        "customer_limit": None,
        "driver_limit": None,
    }


@router.get("/drivers", response_model=list[DriverOut])
def drivers(
    _: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    return [
        DriverOut(
            id=user.id,
            display_name=user.display_name,
            phone=user.contact_phone or user.phone,
            vehicle_number=user.vehicle_number,
            vehicle_category=user.vehicle_category,
            approved=user.driver_approved,
            suspended=user.driver_suspended,
        )
        for user in db.scalars(
            select(User).where(User.role == "driver").order_by(User.id)
        ).all()
    ]


@router.patch("/drivers/{driver_id}/approval", response_model=DriverOut)
def approve_driver(
    driver_id: int,
    payload: ApprovalUpdate,
    _: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    driver = db.scalar(
        select(User)
        .where(User.id == driver_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if driver is None or driver.role != "driver":
        raise HTTPException(404, "Driver not found")
    if payload.vehicle_category is not None:
        if not payload.vehicle_verified:
            raise HTTPException(
                422, "Confirm vehicle documents and category verification"
            )
        if payload.vehicle_category != driver.vehicle_category:
            if db.scalar(
                select(Ride.id).where(
                    Ride.driver_id == driver.id,
                    Ride.status.in_(("accepted", "arrived", "started")),
                )
            ) or db.scalar(
                select(RideDispatch.id).where(
                    RideDispatch.driver_id == driver.id,
                    RideDispatch.status == "offered",
                    RideDispatch.expires_at > utc_now(),
                )
            ):
                raise HTTPException(
                    409,
                    "Finish active rides and offers before changing vehicle category",
                )
            audit(
                db,
                "driver.vehicle_category_verified",
                "driver",
                driver.id,
                f"{driver.vehicle_category or 'unassigned'} -> {payload.vehicle_category}; registration={driver.vehicle_number}",
            )
            driver.vehicle_category = payload.vehicle_category
    if payload.approved and (not driver.vehicle_category or not driver.vehicle_number):
        raise HTTPException(
            422, "Assign a verified vehicle category and registration before approval"
        )
    driver.driver_approved = payload.approved
    audit(db, "driver.approval_changed", "driver", driver.id, str(payload.approved))
    db.commit()
    db.refresh(driver)
    return DriverOut(
        id=driver.id,
        display_name=driver.display_name,
        phone=driver.contact_phone or driver.phone,
        vehicle_number=driver.vehicle_number,
        vehicle_category=driver.vehicle_category,
        approved=driver.driver_approved,
        suspended=driver.driver_suspended,
    )


@router.patch("/drivers/{driver_id}/suspension", response_model=DriverOut)
def suspend_driver(
    driver_id: int,
    payload: SuspensionUpdate,
    _: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    driver = db.scalar(
        select(User)
        .where(User.id == driver_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if driver is None or driver.role != "driver":
        raise HTTPException(404, "Driver not found")
    driver.driver_suspended = payload.suspended
    if payload.suspended and driver.location:
        driver.location.available = False
    audit(db, "driver.suspension_changed", "driver", driver.id, str(payload.suspended))
    db.commit()
    db.refresh(driver)
    return DriverOut(
        id=driver.id,
        display_name=driver.display_name,
        phone=driver.contact_phone or driver.phone,
        vehicle_number=driver.vehicle_number,
        vehicle_category=driver.vehicle_category,
        approved=driver.driver_approved,
        suspended=driver.driver_suspended,
    )


@router.get("/customers", response_model=list[CustomerOut])
def customers(
    _: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    return [
        CustomerOut(
            id=user.id,
            display_name=user.display_name,
            phone=user.contact_phone or user.phone,
            active=user.is_active,
            created_at=user.created_at,
        )
        for user in db.scalars(
            select(User).where(User.role == "customer").order_by(User.id)
        ).all()
    ]


@router.patch("/customers/{customer_id}/active", response_model=CustomerOut)
def set_customer_active(
    customer_id: int,
    payload: ActiveUpdate,
    _: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    customer = db.get(User, customer_id)
    if customer is None or customer.role != "customer":
        raise HTTPException(404, "Customer not found")
    customer.is_active = payload.active
    audit(db, "customer.active_changed", "customer", customer.id, str(payload.active))
    db.commit()
    db.refresh(customer)
    return CustomerOut(
        id=customer.id,
        display_name=customer.display_name,
        phone=customer.contact_phone or customer.phone,
        active=customer.is_active,
        created_at=customer.created_at,
    )


@router.get("/audit")
def audit_logs(
    _: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    return [
        {
            "id": entry.id,
            "action": entry.action,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "detail": entry.detail,
            "created_at": entry.created_at,
        }
        for entry in db.scalars(
            select(AuditLog).order_by(AuditLog.id.desc()).limit(100)
        ).all()
    ]


@router.get("/rides", response_model=list[RideOut])
def rides(_: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return [
        ride_out(ride, include_location=False)
        for ride in db.scalars(select(Ride).order_by(Ride.id.desc())).all()
    ]


@router.get("/operations")
def operations(
    _: Principal = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    drivers = db.execute(
        select(User, DriverLocation)
        .join(DriverLocation, DriverLocation.driver_id == User.id, isouter=True)
        .where(User.role == "driver")
        .order_by(User.id)
    ).all()
    failures = db.scalars(
        select(RideEvent)
        .where(RideEvent.event_type.in_(["offer_expired", "no_driver_available"]))
        .order_by(RideEvent.id.desc())
        .limit(20)
    ).all()
    return {
        "drivers": [
            {
                "id": user.id,
                "display_name": user.display_name,
                "vehicle_number": user.vehicle_number,
                "approved": user.driver_approved,
                "available": bool(location and location.available),
                "last_location_at": location.captured_at if location else None,
            }
            for user, location in drivers
        ],
        "active_rides": [
            {
                "id": ride.id,
                "status": ride.status,
                "driver_id": ride.driver_id,
                "updated_at": ride.updated_at,
            }
            for ride in db.scalars(
                select(Ride)
                .where(Ride.status.in_(["matching", "accepted", "arrived", "started"]))
                .order_by(Ride.id.desc())
            ).all()
        ],
        "failures": [
            {
                "ride_id": event.ride_id,
                "type": event.event_type,
                "created_at": event.created_at,
            }
            for event in failures
        ],
    }
