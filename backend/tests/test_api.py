"""Integration tests: FastAPI routes + service + conflict engine with an
in-memory fake of the Google Calendar API (no network)."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

os.environ.update(
    FRONTEND_SERVICE_KEY="web-secret",
    ALLOWED_EMAILS="a@gmail.com,b@gmail.com",
    API_KEYS="key-a|a@gmail.com|Alice,key-b|b@gmail.com|Bob",
    DEFAULT_TIMEZONE="Asia/Kolkata",
    MONGODB_URI="",
)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
from app import db, gcal  # noqa: E402
from app.main import app  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")


FakeCalendar = gcal.InMemoryCalendar


@pytest.fixture()
def client():
    cal = FakeCalendar()
    gcal.set_calendar(cal)
    store = db.MemoryStore()
    db.set_store(store)
    c = TestClient(app)
    c.cal, c.store = cal, store
    return c


A = {"Authorization": "Bearer key-a"}
B = {"Authorization": "Bearer key-b"}
WEB_B = {"Authorization": "Bearer web-secret", "X-User-Email": "b@gmail.com", "X-User-Name": "Bob"}

DAY = (datetime.now(IST) + timedelta(days=2)).date().isoformat()


def ev(title, s, e, tz="Asia/Kolkata", **kw):
    return {"title": title, "start": f"{DAY}T{s}", "end": f"{DAY}T{e}", "timezone": tz, **kw}


def test_auth_required(client):
    assert client.get("/events").status_code == 401
    assert client.get("/events", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_web_user_must_be_allowed(client):
    h = {"Authorization": "Bearer web-secret", "X-User-Email": "evil@gmail.com"}
    assert client.get("/me", headers=h).status_code == 403
    assert client.get("/me", headers=WEB_B).json()["email"] == "b@gmail.com"


def test_create_and_attribution(client):
    r = client.post("/events", json=ev("Arch review", "14:30", "15:30"), headers=A)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["owner_email"] == "a@gmail.com" and body["source"] == "ai"
    assert client.store.meta[body["id"]]["owner_email"] == "a@gmail.com"


def test_cross_user_conflict_returns_owner_and_suggestions(client):
    client.post("/events", json=ev("Arch review", "14:30", "15:30"), headers=A)
    r = client.post("/events", json=ev("Design sync", "14:00", "15:00"), headers=B)
    assert r.status_code == 409
    d = r.json()
    assert d["conflicts"][0]["owner_email"] == "a@gmail.com"
    assert "Alice's" in d["message"] and "IST" in d["message"]
    assert len(d["suggestions"]) >= 2
    assert client.store.logs and client.store.logs[0]["requested_by"] == "b@gmail.com"
    # booking a suggestion succeeds
    s = d["suggestions"][0]
    r2 = client.post("/events", json={"title": "Design sync", "start": s["start"], "end": s["end"],
                                      "timezone": "Asia/Kolkata"}, headers=B)
    assert r2.status_code == 201, r2.text


def test_back_to_back_allowed(client):
    assert client.post("/events", json=ev("A", "14:00", "15:00"), headers=A).status_code == 201
    assert client.post("/events", json=ev("B", "15:00", "16:00"), headers=B).status_code == 201


def test_conflict_across_timezones(client):
    client.post("/events", json=ev("A", "14:30", "15:30"), headers=A)  # 09:00-10:00 UTC
    r = client.post("/events", json=ev("B", "09:15", "09:45", tz="UTC"), headers=B)
    assert r.status_code == 409
    assert r.json()["suggestions"][0]["start"].endswith("+00:00")


def test_edit_moves_event_keeping_duration_and_ignores_self(client):
    eid = client.post("/events", json=ev("A", "14:00", "15:00"), headers=A).json()["id"]
    r = client.patch(f"/events/{eid}", json={"start": f"{DAY}T14:30"}, headers=A)
    assert r.status_code == 200, r.text
    out = r.json()
    assert datetime.fromisoformat(out["end"]) - datetime.fromisoformat(out["start"]) == timedelta(hours=1)
    assert out["last_modified_by"] == "a@gmail.com"


def test_edit_into_conflict_rejected(client):
    client.post("/events", json=ev("A", "16:00", "17:00"), headers=A)
    eid = client.post("/events", json=ev("B", "10:00", "11:00"), headers=B).json()["id"]
    r = client.patch(f"/events/{eid}", json={"start": f"{DAY}T16:30"}, headers=B)
    assert r.status_code == 409


def test_other_user_can_edit_but_owner_kept(client):
    eid = client.post("/events", json=ev("A", "10:00", "11:00"), headers=A).json()["id"]
    r = client.patch(f"/events/{eid}", json={"title": "Renamed"}, headers=WEB_B)
    assert r.json()["owner_email"] == "a@gmail.com"
    assert r.json()["last_modified_by"] == "b@gmail.com"


def test_delete(client):
    eid = client.post("/events", json=ev("A", "10:00", "11:00"), headers=A).json()["id"]
    assert client.delete(f"/events/{eid}", headers=B).status_code == 200
    assert client.delete(f"/events/{eid}", headers=B).status_code == 404
    assert client.store.meta[eid]["deleted_by"] == "b@gmail.com"


def test_search_and_list(client):
    client.post("/events", json=ev("Architecture review", "10:00", "11:00"), headers=A)
    client.post("/events", json=ev("Lunch", "12:00", "13:00"), headers=A)
    r = client.get("/events", params={"q": "architecture", "start": f"{DAY}T00:00", "end": f"{DAY}T23:59"}, headers=B)
    assert [e["title"] for e in r.json()] == ["Architecture review"]


def test_availability(client):
    client.post("/events", json=ev("A", "09:00", "17:00"), headers=A)
    r = client.get("/availability", params={"day": DAY, "duration_minutes": 60}, headers=A)
    slots = r.json()["free_slots"]
    assert [s["start"][11:16] for s in slots] == ["17:00"]


def test_validation(client):
    assert client.post("/events", json=ev("x", "15:00", "14:00"), headers=A).status_code == 422
    assert client.post("/events", json=ev("x", "14:00", "15:00", tz="Mars/Base"), headers=A).status_code == 422


def test_allow_conflict_flag(client):
    client.post("/events", json=ev("A", "14:00", "15:00"), headers=A)
    r = client.post("/events", json=ev("B", "14:00", "15:00", allow_conflict=True), headers=B)
    assert r.status_code == 201
