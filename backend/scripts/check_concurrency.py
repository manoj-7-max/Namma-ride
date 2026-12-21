"""PostgreSQL smoke test proving a ride row lock permits one assignment only."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import issue_token
from app.database import get_engine
from app.main import app
from app.models import Ride, User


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


if __name__ == "__main__":
    main()
