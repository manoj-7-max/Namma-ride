"""PostgreSQL smoke test proving a ride row lock permits one assignment only."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, issue_token
from app.database import get_engine
from app.main import app
from app.models import Ride, User
from app.routers.rides import accept_ride


def main():
    engine = get_engine()
    with Session(engine) as db:
        customer = User(
            phone="+919000000001", display_name="Concurrency customer", role="customer"
        )
        drivers = [
            User(
                phone=f"+91900000000{number}",
                display_name=f"Concurrency driver {number}",
                role="driver",
                driver_approved=True,
                vehicle_category="auto",
                vehicle_number=f"TN19TEST{number}",
            )
            for number in (2, 3)
        ]
        db.add_all([customer, *drivers])
        db.flush()
        ride = Ride(
            customer_id=customer.id,
            pickup="Lock test pickup",
            dropoff="Lock test drop-off",
            distance_tenths_km=10,
            estimated_fare_paise=6500,
            status="requested",
        )
        db.add(ride)
        db.commit()
        ride_id, driver_ids = ride.id, [driver.id for driver in drivers]
        customer_id = customer.id

    barrier = Barrier(2)

    def claim(driver_id: int) -> int:
        with TestClient(app) as client:
            barrier.wait()
            return client.post(
                f"/api/v1/driver/requests/{ride_id}/accept",
                headers={"Authorization": f"Bearer {issue_token('driver', driver_id)}"},
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, driver_ids))
    assert sorted(results) == [200, 409], results
    with Session(engine) as db:
        assigned = db.get(Ride, ride_id)
        assert assigned.driver_id in driver_ids and assigned.status == "accepted"
        assigned.status = "completed"
        db.commit()

    def book(_: int) -> int:
        with TestClient(app) as client:
            barrier.wait()
            return client.post(
                "/api/v1/rides",
                headers={
                    "Authorization": f"Bearer {issue_token('customer', customer_id)}"
                },
                json={
                    "pickup": "Test pickup",
                    "dropoff": "Test dropoff",
                    "estimated_distance_km": 1,
                },
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(book, range(2)))
    assert sorted(results) == [201, 409], results
    with Session(engine) as db:
        second = User(
            phone="+919000000004", display_name="Second customer", role="customer"
        )
        db.add(second)
        db.flush()
        db.add(
            Ride(
                customer_id=second.id,
                pickup="Other pickup",
                dropoff="Other dropoff",
                distance_tenths_km=10,
                estimated_fare_paise=6500,
                status="requested",
            )
        )
        db.commit()
        pending = list(db.scalars(select(Ride.id).where(Ride.status == "requested")))
        assert len(pending) == 2

    def claim_as_same_driver(target: int) -> int:
        with TestClient(app) as client:
            barrier.wait()
            return client.post(
                f"/api/v1/driver/requests/{target}/accept",
                headers={
                    "Authorization": f"Bearer {issue_token('driver', driver_ids[0])}"
                },
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim_as_same_driver, pending))
    assert sorted(results) == [200, 409], results
    print(
        "PostgreSQL API concurrency passed: one assignment and one booking committed."
    )


def check_stale_category():
    engine = get_engine()
    ready = Event()
    changed = Event()
    with Session(engine) as db:
        customer = User(
            phone="+919000000005", display_name="Race customer", role="customer"
        )
        driver = User(
            phone="+919000000006",
            display_name="Race driver",
            role="driver",
            driver_approved=True,
            vehicle_category="auto",
            vehicle_number="TN19RACE",
        )
        db.add_all([customer, driver])
        db.flush()
        ride = Ride(
            customer_id=customer.id,
            pickup="Station",
            dropoff="Market",
            distance_tenths_km=10,
            estimated_fare_paise=5000,
            vehicle_category="auto",
            status="requested",
        )
        db.add(ride)
        db.commit()
        did, rid = driver.id, ride.id

    def attempt():
        with Session(engine) as db:
            stale = db.get(User, did)
            assert stale.vehicle_category == "auto"
            principal = Principal(role="driver", user=stale)
            ready.set()
            assert changed.wait(10)
            try:
                accept_ride(rid, principal, db)
            except HTTPException as error:
                assert error.status_code == 409
                return
            raise AssertionError("Accepted with stale vehicle category")

    with ThreadPoolExecutor(1) as executor:
        result = executor.submit(attempt)
        assert ready.wait(10)
        with Session(engine) as db:
            driver = db.scalar(select(User).where(User.id == did).with_for_update())
            driver.vehicle_category = "car"
            db.commit()
        changed.set()
        result.result(timeout=15)
    with Session(engine) as db:
        assert db.get(Ride, rid).driver_id is None
    print("Stale Auto session rejected after committed Car verification")


if __name__ == "__main__":
    main()
    check_stale_category()
