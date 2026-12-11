from fastapi.testclient import TestClient

from main import app, opening_hours
from datetime import date, time 

client = TestClient(app)


def test_list_treatments():
    response = client.get("/treatments")
    assert response.status_code == 200


def test_treatment_not_found():
    response = client.get("/treatments/99")
    assert response.status_code == 404


def test_invalid_id():
    response = client.get("/treatments/abc")
    assert response.status_code == 422


def test_create_treatment():
    response = client.post("/treatments", json={"name": "cupping", "price": 40})
    assert response.status_code == 200
    assert response.json()["name"] == "cupping"
    new_id = response.json()["id"]
    client.delete(f"/treatments/{new_id}")


def test_create_missing_price():
    response = client.post("/treatments", json={"name": "cupping"})
    assert response.status_code == 422


def test_delete_treatments():
    created = client.post("/treatments", json={"name": "test delete", "price": 1})
    new_id = created.json()["id"]

    response = client.delete(f"/treatments/{new_id}")
    assert response.status_code == 200

    response = client.delete(f"/treatments/{new_id}")
    assert response.status_code == 404


def test_missing_treatment_logs_warning(caplog):
    client.get("/treatments/99")
    assert "Treatment not found: 99" in caplog.text


def test_create_and_delete_bookings():
    t = client.post("/treatments", json={"name": "test booking treatment", "price": 1})
    treatment_id = t.json()["id"]

    b = client.post(
        "/bookings",
        json={
            "client_name": "Test",
            "client_phone": "07000000000",
            "treatment_id": treatment_id,
            "starts_at": "2026-12-01T10:00:00Z",
        },
    )
    assert b.status_code == 200
    booking_id = b.json()["id"]

    assert client.delete(f"/bookings/{booking_id}").status_code == 200
    assert client.delete(f"/treatments/{treatment_id}").status_code == 200


def test_booking_unknown_treatment():
    response = client.post(
        "/bookings",
        json={
            "client_name": "Test",
            "client_phone": "07000000000",
            "treatment_id": 999999,
            "starts_at": "2026-12-01T10:00:00Z",
        },
    )
    assert response.status_code == 404


def test_booking_bad_date():
    response = client.post(
        "/bookings",
        json={
            "client_name": "Test",
            "client_phone": "07000000000",
            "treatment_id": 1,
            "starts_at": "next tuesday",
        },
    )
    assert response.status_code == 422


def test_list_bookings():
    response = client.get("/bookings")
    assert response.status_code == 200


def test_double_booking_returns_409():
    t = client.post("/treatments", json={"name": "test double booking", "price": 1})
    treatment_id = t.json()["id"]
    slot = {
        "client_name": "Test",
        "client_phone": "07000000000",
        "treatment_id": treatment_id,
        "starts_at": "2030-01-01T09:00:00Z",
    }

    first = client.post("/bookings", json=slot)
    assert first.status_code == 200

    second = client.post("/bookings", json=slot)
    assert second.status_code == 409

    client.delete(f"/bookings/{first.json()['id']}")
    client.delete(f"/treatments/{treatment_id}")


def test_bad_treatment_value():
    response = client.post("/treatments", json={"name": "", "price": -50})
    assert response.status_code == 422
    assert len(response.json()["detail"]) == 2


def test_bookings_include_treatment_name():
    t = client.post("/treatments", json={"name": "join test treatment", "price": 1})
    treatment_id = t.json()["id"]
    b = client.post(
        "/bookings",
        json={
            "client_name": "Test",
            "client_phone": "07000000000",
            "treatment_id": treatment_id,
            "starts_at": "2030-02-01T09:00:00Z",
        },
    )
    booking_id = b.json()["id"]

    response = client.get("/bookings")
    mine = [x for x in response.json() if x["id"] == booking_id][0]
    assert mine["treatment_name"] == "join test treatment"

    client.delete(f"/bookings/{booking_id}")
    client.delete(f"/treatments/{treatment_id}")


def test_bookings_filter_by_day():
    t = client.post("/treatments", json={"name": "day filter test", "price": 1})
    treatment_id = t.json()["id"]
    b = client.post(
        "/bookings",
        json={
            "client_name": "Test",
            "client_phone": "07000000000",
            "treatment_id": treatment_id,
            "starts_at": "2030-03-01T09:00:00Z",
        },
    )
    booking_id = b.json()["id"]

    same_day = client.get("/bookings?day=2030-03-01").json()
    other_day = client.get("/bookings?day=2030-03-02").json()

    assert len(same_day) == 1
    assert len(other_day) == 0

    client.delete(f"/bookings/{booking_id}")
    client.delete(f"/treatments/{treatment_id}")


def test_bookings_bad_day():
    response = client.get("/bookings?day=tomorrow")
    assert response.status_code == 422


def test_treatment_duration():
    with_duration = client.post(
        "/treatments",
        json={"name": "duration test", "price": 1, "duration_minutes": 45},
    )
    without = client.post("/treatments", json={"name": "default test", "price": 1})

    assert with_duration.json()["duration_minutes"] == 45
    assert without.json()["duration_minutes"] == 60

    client.delete(f"/treatments/{with_duration.json()['id']}")
    client.delete(f"/treatments/{without.json()['id']}")


def test_get_treatments_include_duration():
    created = client.post("/treatments", json={"name": "Duration check", "price": 40, "duration_minutes": 30})
    treatment_id = created.json()["id"]

    one = client.get(f"/treatments/{treatment_id}")
    assert one.json()["duration_minutes"] == 30

    all_treatments = client.get("/treatments").json()
    match = [t for t in all_treatments if t["id"] == treatment_id]
    assert match[0]["duration_minutes"] == 30

    deleted = client.delete(f"/treatments/{treatment_id}")
    assert deleted.status_code == 200


def test_opening_hours():
    assert opening_hours(date(2026, 12, 12)) == (time(10, 30), time(19, 0)) # Saturday
    assert opening_hours(date(2026, 12, 14)) == (time(17, 30), time(22, 30)) # Monday
