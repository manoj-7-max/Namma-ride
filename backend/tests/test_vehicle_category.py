from conftest import engine
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_phase3 import admin_headers, approve, bearer, client, location, register

from app.models import AuditLog, RideDispatch, User


def assign(driver, category, **extra):
    return client.patch(
        f"/api/v1/admin/drivers/{driver['user']['id']}/approval",
        headers=admin_headers(),
        json=dict(
            approved=True, vehicle_category=category, vehicle_verified=True, **extra
        ),
    )


def book(customer, category, coordinates=True):
    payload = dict(
        pickup="Station",
        dropoff="Market",
        estimated_distance_km=2,
        vehicle_category=category,
    )
    if coordinates:
        payload.update(
            pickup_latitude=12.508,
            pickup_longitude=79.884,
            dropoff_latitude=12.51,
            dropoff_longitude=79.89,
        )
    response = client.post("/api/v1/rides", headers=bearer(customer), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_only_admin_can_verify_and_approve_category():
    driver = register("driver", "9876543001", "Driver", "TN19AB1234")
    customer = register("customer", "9876543002", "Rider")
    path = f"/api/v1/admin/drivers/{driver['user']['id']}/approval"
    assert (
        client.patch(
            path,
            headers=bearer(driver),
            json=dict(approved=True, vehicle_category="auto", vehicle_verified=True),
        ).status_code
        == 403
    )
    assert (
        client.patch(
            path,
            headers=bearer(customer),
            json=dict(approved=True, vehicle_category="auto", vehicle_verified=True),
        ).status_code
        == 403
    )
    assert (
        client.patch(
            path, headers=admin_headers(), json=dict(approved=True)
        ).status_code
        == 422
    )
    assert (
        client.patch(
            path,
            headers=admin_headers(),
            json=dict(approved=True, vehicle_category="auto"),
        ).status_code
        == 422
    )
    for invalid in ("bike", "bus", "AUTO"):
        assert assign(driver, invalid).status_code == 422
    assert assign(customer, "auto").status_code == 404
    assert assign(driver, "car").status_code == 200
    assert (
        client.get("/api/v1/auth/session", headers=bearer(driver)).json()[
            "vehicle_category"
        ]
        == "car"
    )
    listed = client.get("/api/v1/admin/drivers", headers=admin_headers()).json()
    assert listed[0]["vehicle_category"] == "car" and listed[0]["approved"]
    with Session(engine) as db:
        event = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "driver.vehicle_category_verified"
            )
        )
        assert "unassigned -> car" in event.detail and "TN19AB1234" in event.detail


def test_dispatch_skips_nearer_wrong_category_and_accept_rechecks():
    rider = register("customer", "9876543000", "Rider")
    auto = register("driver", "9876543001", "Auto Driver", "TN19AB1234")
    car = register("driver", "9876543002", "Car Driver", "TN19AB5678")
    approve(auto, "auto")
    approve(car, "car")
    for driver, lat in ((auto, 12.508), (car, 12.509)):
        assert (
            client.put(
                "/api/v1/driver/location",
                headers=bearer(driver),
                json=location(latitude=lat),
            ).status_code
            == 200
        )
    for category in ("auto", "car"):
        nearby = client.get(
            "/api/v1/drivers/nearby",
            headers=bearer(rider),
            params=dict(latitude=12.508, longitude=79.884, vehicle_category=category),
        )
        assert nearby.status_code == 200 and nearby.json()["available_count"] == 1
    ride = book(rider, "car")
    assert ride["status"] == "matching"
    with Session(engine) as db:
        assert (
            db.scalar(
                select(RideDispatch.driver_id).where(RideDispatch.ride_id == ride["id"])
            )
            == car["user"]["id"]
        )
    assert client.get("/api/v1/driver/requests", headers=bearer(auto)).json() == []
    assert (
        client.post(
            f"/api/v1/driver/requests/{ride['id']}/accept", headers=bearer(auto)
        ).status_code
        == 409
    )
    assert (
        assign(car, "auto").status_code == 409
    )  # Outstanding offer prevents reassignment.
    assert (
        client.post(
            f"/api/v1/driver/requests/{ride['id']}/accept", headers=bearer(car)
        ).status_code
        == 200
    )
    assert (
        assign(car, "auto").status_code == 409
    )  # Active ride also prevents reassignment.
    for status in ("arrived", "started", "completed"):
        assert (
            client.patch(
                f"/api/v1/rides/{ride['id']}/status",
                headers=bearer(car),
                json=dict(status=status),
            ).status_code
            == 200
        )
    assert assign(car, "auto").status_code == 200
    assert book(rider, "car")["status"] == "no_driver_available"


def test_legacy_requests_require_matching_category_and_unassigned_is_ineligible():
    rider = register("customer", "9876543000", "Rider")
    driver = register("driver", "9876543001", "Driver", "TN19AB1234")
    # Existing approved registrations are left unassigned by the migration.
    with Session(engine) as db:
        db.get(User, driver["user"]["id"]).driver_approved = True
        db.commit()
    assert (
        client.get("/api/v1/driver/requests", headers=bearer(driver)).status_code == 403
    )
    assert (
        client.put(
            "/api/v1/driver/location", headers=bearer(driver), json=location()
        ).status_code
        == 403
    )
    assert book(rider, "car", coordinates=False)["status"] == "requested"
    assert assign(driver, "auto").status_code == 200
    assert client.get("/api/v1/driver/requests", headers=bearer(driver)).json() == []
    rides = client.get("/api/v1/rides/mine", headers=bearer(rider)).json()
    rid = rides[0]["id"]
    assert (
        client.post(
            f"/api/v1/driver/requests/{rid}/accept", headers=bearer(driver)
        ).status_code
        == 409
    )
    assert assign(driver, "car").status_code == 200
    assert (
        len(client.get("/api/v1/driver/requests", headers=bearer(driver)).json()) == 1
    )
    assert (
        client.post(
            f"/api/v1/driver/requests/{rid}/accept", headers=bearer(driver)
        ).status_code
        == 200
    )
