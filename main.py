from psycopg.errors import ForeignKeyViolation, UniqueViolation
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from datetime import date, datetime, time, timedelta 
from pydantic import BaseModel, Field

import logging

import os
import psycopg

DATABASE_URL = os.environ["DATABASE_URL"]

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    with psycopg.connect(DATABASE_URL) as conn:
        with open("schema.sql") as f:
            conn.execute(f.read())
    yield


app = FastAPI(lifespan=lifespan)


class Treatment(BaseModel):
    name: str = Field(min_length=1)
    price: int = Field(gt=0)
    duration_minutes: int = Field(default=60, gt=0)


class Booking(BaseModel):
    client_name: str = Field(min_length=1)
    client_phone: str = Field(min_length=1)
    treatment_id: int
    starts_at: datetime
    

class AvailabilityRequest(BaseModel):
    day: date
    treatment_id: int
    

def opening_hours(day: date) -> tuple[time, time]:
    if day.weekday() >= 5: # Saturday or Sunday
        return time(10, 30), time(19, 0)
    return time(17, 30), time (22, 30)


def available_slots(day: date, duration_minutes: int, bookings: list[tuple[datetime, datetime]]) -> list[datetime]:
    open_t, close_t = opening_hours(day)
    start = datetime.combine(day, open_t)
    close = datetime.combine(day, close_t)
    length = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=15)

    slots = []
    while start + length <= close:
        end = start + length
        clash = any (start < b_end and end > b_start for b_start, b_end in bookings)
        if not clash:
            slots.append(start)
        start += step
    return slots


@app.get("/")
def home():
    return {"clinic": "Hainault Health Clinic", "status": "open"}


@app.get("/treatments")
def treatments():
    with psycopg.connect(DATABASE_URL) as conn:
        rows = conn.execute(
            "SELECT id, name, price, duration_minutes FROM treatments ORDER BY id"
        ).fetchall()
    return [{"id": r[0], "name": r[1], "price": r[2], "duration_minutes": r[3]} for r in rows]


@app.get("/treatments/{treatment_id}")
def get_treatment(treatment_id: int):
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT id, name, price, duration_minutes FROM treatments WHERE id = %s", (treatment_id,)
        ).fetchone()
    if row is None:
        logger.warning("Treatment not found: %s", treatment_id)
        raise HTTPException(status_code=404, detail="Treatment not found")
    return {"id": row[0], "name": row[1], "price": row[2], "duration_minutes": row[3]}


@app.post("/treatments")
def add_treatment(treatment: Treatment):
    logger.info("Creating treatment: %s", treatment.name)
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "INSERT INTO treatments (name, price, duration_minutes) "
            "VALUES (%s, %s, %s) RETURNING id, name, price, duration_minutes",
            (treatment.name, treatment.price, treatment.duration_minutes),
        ).fetchone()
        if row is None:
            logger.error("Treatment insert returned no row")
            raise HTTPException(status_code=500, detail="Failed to create treatment")
    return {"id": row[0], "name": row[1], "price": row[2], "duration_minutes": row[3]}


@app.delete("/treatments/{treatment_id}")
def delete_treatment(treatment_id: int):
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            row = conn.execute(
                "DELETE FROM treatments WHERE id = %s RETURNING id, name, price",
                (treatment_id,),
            ).fetchone()
    except ForeignKeyViolation:
        logger.warning("Treatment %s has bookings, not deleted", treatment_id)
        raise HTTPException(
            status_code=409, detail="Treatment has bookings and can't be deleted"
        )
    if row is None:
        logger.warning("Treatment not found: %s", treatment_id)
        raise HTTPException(status_code=404, detail="Treatment not found")
    return {"deleted": {"id": row[0], "name": row[1], "price": row[2]}}


@app.post("/bookings")
def add_booking(booking: Booking):
    logger.info("Creating booking for the treatment %s", booking.treatment_id)
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            row = conn.execute(
                "INSERT INTO bookings (client_name, client_phone, treatment_id, starts_at) "
                "VALUES (%s, %s, %s, %s) RETURNING id, client_name, client_phone, treatment_id, starts_at",
                (
                    booking.client_name,
                    booking.client_phone,
                    booking.treatment_id,
                    booking.starts_at,
                ),
            ).fetchone()
    except ForeignKeyViolation:
        raise HTTPException(status_code=404, detail="Treatment not found")
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="That time slot is already booked")
    if row is None:
        raise HTTPException(status_code=500, detail="Failed to create booking")
    return {
        "id": row[0],
        "client_name": row[1],
        "client_phone": row[2],
        "treatment_id": row[3],
        "starts_at": row[4],
    }


@app.get("/bookings")
def list_bookings(day: date | None = None):
    sql = (
        "SELECT bookings.id, bookings.client_name, bookings.client_phone, "
        "bookings.treatment_id, treatments.name, bookings.starts_at "
        "FROM bookings "
        "JOIN treatments ON bookings.treatment_id = treatments.id "
    )
    params = ()
    if day is not None:
        sql += "WHERE bookings.starts_at::date = %s "
        params = (day,)
    sql += "ORDER BY bookings.starts_at"

    with psycopg.connect(DATABASE_URL) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r[0],
            "client_name": r[1],
            "client_phone": r[2],
            "treatment_id": r[3],
            "treatment_name": r[4],
            "starts_at": r[5],
        }
        for r in rows
    ]


def find_slots(day: date, treatment_id: int) -> dict:
    with psycopg.connect(DATABASE_URL) as conn:
        treatment = conn.execute(
            "SELECT duration_minutes FROM treatments WHERE id = %s",
            (treatment_id,),
        ).fetchone()
        if treatment is None:
            raise HTTPException(status_code=404, detail="Treatment not found")

        rows = conn.execute(
            "SELECT bookings.starts_at, treatments.duration_minutes "
            "FROM bookings "
            "JOIN treatments ON bookings.treatment_id = treatments.id "
            "WHERE bookings.starts_at::date = %s",
            (day,),
        ).fetchall()

    bookings = []
    for r in rows:
        b_start = r[0].replace(tzinfo=None)
        bookings.append((b_start, b_start + timedelta(minutes=r[1])))
    slots = available_slots(day, treatment[0], bookings)
    return {"day": day, "treatment_id": treatment_id, "slots": slots}


@app.get("/availability")
def availability(day: date, treatment_id: int):
    return find_slots(day, treatment_id)


@app.post("/availability")
def availability_post(request: AvailabilityRequest):
    return find_slots(request.day, request.treatment_id)


@app.delete("/bookings/{booking_id}")
def delete_booking(booking_id: int):
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "DELETE FROM bookings WHERE id = %s RETURNING id",
            (booking_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return {"deleted": {"id": row[0]}}
