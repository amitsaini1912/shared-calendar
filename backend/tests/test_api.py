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


# ---------------------------------------------------------------- Google failures -> 502
class _FailingCalendar:
    """Every call raises the given exception, like a broken Google connection."""

    def __init__(self, exc):
        self.exc = exc

    def __getattr__(self, _name):
        def boom(*_a):
            raise self.exc
        return boom


def _http_error(status, reason):
    import httplib2
    from googleapiclient.errors import HttpError

    content = ('{"error":{"message":"%s"}}' % reason).encode()
    return HttpError(httplib2.Response({"status": status}), content)


SECRET_LOOKING = "1//super-secret-refresh-token"


@pytest.mark.parametrize("method,path,body", [
    ("get", "/events", None),
    ("post", "/events", ev("X", "10:00", "11:00")),
    ("patch", "/events/ev1", {"title": "Y"}),
    ("delete", "/events/ev1", None),
    ("get", f"/availability?day={DAY}", None),
])
def test_refresh_error_becomes_502_without_secrets(client, method, path, body):
    from google.auth.exceptions import RefreshError

    gcal.set_calendar(_FailingCalendar(RefreshError(
        f"invalid_client: The OAuth client was not found. token={SECRET_LOOKING}",
        {"error": "invalid_client", "error_description": "The OAuth client was not found."},
    )))
    r = client.request(method, path, json=body, headers=A)
    assert r.status_code == 502
    msg = r.json()["detail"]
    assert "authentication failed (invalid_client)" in msg
    assert SECRET_LOOKING not in msg


def test_google_http_error_becomes_502(client):
    gcal.set_calendar(_FailingCalendar(_http_error(403, "Insufficient Permission")))
    r = client.post("/events", json=ev("X", "10:00", "11:00"), headers=A)
    assert r.status_code == 502
    assert r.json()["detail"] == "Google Calendar API error 403: Insufficient Permission"


def test_google_404_maps_to_404(client):
    gcal.set_calendar(_FailingCalendar(_http_error(404, "Not Found")))
    assert client.delete("/events/missing", headers=A).status_code == 404


def test_db_write_failure_does_not_fail_calendar_change(client):
    class Broken:
        def __getattr__(self, name):
            def boom(*a, **k):
                raise RuntimeError("mongo down")
            return boom

    db.set_store(db.SafeStore(Broken()))
    r = client.post("/events", json=ev("Kept", "10:00", "11:00"), headers=A)
    assert r.status_code == 201
    assert len(client.cal.events) == 1
    assert client.get("/conflicts/logs", headers=A).status_code == 503


def test_conflict_with_legacy_calcutta_tz_names_owner(client):
    assert client.post("/events", json=ev("Architecture review", "14:30", "15:00"), headers=A).status_code == 201
    r = client.post("/events", json=ev("Design sync", "14:00", "15:00", tz="Asia/Calcutta"), headers=B)
    assert r.status_code == 409
    d = r.json()
    assert d["conflicts"][0]["owner_email"] == "a@gmail.com"
    assert "Alice's" in d["message"]
    assert len(d["suggestions"]) >= 2


def test_conflict_still_409_when_db_is_down(client):
    assert client.post("/events", json=ev("Architecture review", "14:30", "15:30"), headers=A).status_code == 201

    class Broken:
        def __getattr__(self, name):
            def boom(*a, **k):
                raise RuntimeError("mongo down")
            return boom

    db.set_store(db.SafeStore(Broken()))
    r = client.post("/events", json=ev("Design sync", "14:00", "15:00"), headers=B)
    assert r.status_code == 409
    assert r.json()["suggestions"]


def test_configured_display_name_wins_for_web_users_and_old_events(client):
    h = {**WEB_B, "X-User-Name": "Google Profile Name"}
    assert client.get("/me", headers=h).json()["name"] == "Bob"
    client.cal.insert({"summary": "Old", "start": {"dateTime": f"{DAY}T10:00:00+05:30"},
                       "end": {"dateTime": f"{DAY}T11:00:00+05:30"},
                       "extendedProperties": {"private": {"owner_email": "a@gmail.com", "owner_name": "Old Name"}}})
    r = client.get("/events", params={"start": f"{DAY}T00:00:00", "end": f"{DAY}T23:59:00"}, headers=A)
    assert [e["owner_name"] for e in r.json()] == ["Alice"]


def test_network_error_becomes_502(client):
    import ssl

    gcal.set_calendar(_FailingCalendar(ssl.SSLError("record layer failure")))
    r = client.get("/events", headers=A)
    assert r.status_code == 502
    assert "Network error" in r.json()["detail"]
