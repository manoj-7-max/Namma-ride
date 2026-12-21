"""Loopback staging only. Run with a fresh migrated rc_capacity_{100,500,1000}
Postgres database and the backend installed. Use unique random local secrets.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from threading import Thread
from time import perf_counter, sleep

import httpx
import uvicorn
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.auth import issue_token, utc_now
from app.config import get_settings
from app.database import get_engine
from app.main import app
from app.models import DriverLocation, Ride, RideDispatch, User

cfg = get_settings()
n = int(cfg.db_name.split("_")[-1])
if (
    cfg.db_host != "127.0.0.1"
    or n not in (100, 500, 1000)
    or cfg.db_name != f"rc_capacity_{n}"
    or not cfg.pilot_service_area
):
    raise SystemExit("fresh isolated staging DB and service area required")
engine = get_engine()
drivers = n // 10
workers = {100: 5, 500: 15, 1000: 30}[n]
with Session(engine) as db:
    if db.scalar(select(func.count(User.id))):
        raise SystemExit("database must be empty")
    for i in range(n):
        driver = i < drivers
        db.add(
            User(
                id=i + 1,
                display_name=f"Test {i}",
                email=f"test{i}@example.org",
                role="driver" if driver else "customer",
                driver_approved=driver,
                vehicle_category=("car" if i % 2 else "auto") if driver else None,
                vehicle_number=f"TN19TEST{i}" if driver else None,
            )
        )
    db.flush()
    for i in range(drivers):
        db.add(
            DriverLocation(
                driver_id=i + 1,
                latitude=12.508 + i * 0.0001,
                longitude=79.884,
                accuracy_m=10,
                captured_at=utc_now(),
                available=True,
            )
        )
    db.commit()
sql = []


@event.listens_for(engine, "before_cursor_execute")
def start(conn, cursor, statement, parameters, context, executemany):
    context.started = perf_counter()


@event.listens_for(engine, "after_cursor_execute")
def end(conn, cursor, statement, parameters, context, executemany):
    sql.append((perf_counter() - context.started) * 1000)


server = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=18931, log_level="error")
)
thread = Thread(target=server.run, daemon=True)
thread.start()
while not server.started and thread.is_alive():
    sleep(0.05)
if not server.started:
    raise SystemExit("server failed")
codes = []
lat = []
client = httpx.Client(
    base_url="http://127.0.0.1:18931/api/v1/", timeout=45, trust_env=False
)


def call(uid, method, path, body=None):
    auth = issue_token("driver" if uid <= drivers else "customer", uid)
    t = perf_counter()
    res = client.request(
        method, path, headers={"Authorization": "Bearer " + auth}, json=body
    )
    lat.append((perf_counter() - t) * 1000)
    codes.append(res.status_code)
    return res.json()


def journey(i):
    uid = drivers + 1 + i
    call(uid, "GET", "rides/mine")
    call(uid, "GET", "drivers/nearby?latitude=12.508&longitude=79.884")
    data = dict(vehicle_category="car" if i % 2 else "auto", estimated_distance_km=2)
    call(uid, "POST", "rides/estimate", data)
    ride = call(
        uid,
        "POST",
        "rides",
        dict(
            **data,
            pickup="Station",
            dropoff="Market",
            pickup_latitude=12.508 + (i % drivers) * 0.0001,
            pickup_longitude=79.884,
            dropoff_latitude=12.519,
            dropoff_longitude=79.89,
        ),
    )
    if ride.get("status") != "matching":
        return "unmatched"
    rid = ride["id"]
    with Session(engine) as db:
        driver = db.scalar(
            select(RideDispatch.driver_id).where(
                RideDispatch.ride_id == rid, RideDispatch.status == "offered"
            )
        )
    if not driver:
        return "missing"
    if i % 5 == 0:
        return call(uid, "PATCH", f"rides/{rid}/status", {"status": "cancelled"}).get(
            "status"
        )
    if (
        call(driver, "POST", f"driver/requests/{rid}/accept").get("status")
        != "accepted"
    ):
        return "failed"
    for status in ("arrived", "started", "completed"):
        if (
            call(driver, "PATCH", f"rides/{rid}/status", {"status": status}).get(
                "status"
            )
            != status
        ):
            return "failed"
    return "completed"


def p95(samples):
    return round(sorted(samples)[ceil(len(samples) * 0.95) - 1], 2)


t = perf_counter()
with ThreadPoolExecutor(workers) as pool:
    results = Counter(pool.map(journey, range(workers * 4)))
elapsed = perf_counter() - t
server.should_exit = True
thread.join()
with Session(engine) as db:
    print(
        "db rides",
        db.execute(select(Ride.status, func.count()).group_by(Ride.status)).all(),
    )
print(
    n,
    workers,
    len(lat),
    Counter(codes),
    results,
    "p50/p95 ms",
    round(median(lat), 2),
    p95(lat),
    "SQL count/p95",
    len(sql),
    p95(sql),
    "seconds/rps",
    round(elapsed, 2),
    round(len(lat) / elapsed, 2),
)
