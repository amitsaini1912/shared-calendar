"""Business logic: Google Calendar sync + conflict engine + persistence."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .auth import User
from .conflicts import BusyInterval, ensure_aware, find_conflicts, suggest_slots
from .config import get_settings
from .db import get_store
from .gcal import get_calendar
from .schemas import EventCreate, EventOut, EventUpdate

log = logging.getLogger(__name__)


class ConflictError(Exception):
    def __init__(self, detail: dict):
        self.detail = detail


# ---------------------------------------------------------------- formatting
def _fmt_time(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def fmt_range(start: datetime, end: datetime, tz: str) -> str:
    z = ZoneInfo(tz)
    s, e = start.astimezone(z), end.astimezone(z)
    day = s.strftime("%a %d %b").replace(" 0", " ")
    if s.date() == e.date():
        return f"{day}, {_fmt_time(s)} – {_fmt_time(e)} {s.tzname()}"
    return f"{day} {_fmt_time(s)} – {e.strftime('%a %d %b')} {_fmt_time(e)} {s.tzname()}"


# ---------------------------------------------------------------- parsing
def _parse_dt(part: dict, fallback_tz: str) -> tuple[datetime | None, bool]:
    if not part:
        return None, False
    if "dateTime" in part:
        dt = datetime.fromisoformat(part["dateTime"].replace("Z", "+00:00"))
        return ensure_aware(dt, part.get("timeZone") or fallback_tz), False
    if "date" in part:
        d = date.fromisoformat(part["date"])
        return datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(part.get("timeZone") or fallback_tz)), True
    return None, False


def owner_of(g: dict) -> tuple[str, str]:
    priv = (g.get("extendedProperties") or {}).get("private") or {}
    creator = g.get("creator") or {}
    organizer = g.get("organizer") or {}
    email = priv.get("owner_email") or creator.get("email") or organizer.get("email") or "unknown"
    name = priv.get("owner_name") or creator.get("displayName") or email.split("@")[0]
    return email.lower(), get_settings().display_name(email, name)


def to_out(g: dict) -> EventOut:
    tz = get_settings().default_tz
    start, all_day = _parse_dt(g.get("start") or {}, tz)
    end, _ = _parse_dt(g.get("end") or {}, tz)
    email, name = owner_of(g)
    priv = (g.get("extendedProperties") or {}).get("private") or {}
    return EventOut(
        id=g["id"],
        title=g.get("summary") or "(no title)",
        description=g.get("description"),
        start=start,
        end=end,
        all_day=all_day,
        timezone=(g.get("start") or {}).get("timeZone"),
        owner_email=email,
        owner_name=name,
        last_modified_by=priv.get("last_modified_by"),
        source=priv.get("source") or "google_calendar",
        html_link=g.get("htmlLink"),
        updated=g.get("updated"),
    )


def to_busy(g: dict) -> BusyInterval | None:
    """Timed, non-cancelled, opaque events block time. All-day events and
    events marked 'Free' (transparent) do not."""
    if g.get("status") == "cancelled" or g.get("transparency") == "transparent":
        return None
    if "dateTime" not in (g.get("start") or {}):
        return None
    out = to_out(g)
    return BusyInterval(
        start=out.start, end=out.end, event_id=out.id, title=out.title,
        owner_email=out.owner_email, owner_name=out.owner_name,
    )


# ---------------------------------------------------------------- helpers
def _day_bounds(dt: datetime, tz: str) -> tuple[datetime, datetime]:
    z = ZoneInfo(tz)
    d = dt.astimezone(z).date()
    start = datetime(d.year, d.month, d.day, tzinfo=z)
    return start, start + timedelta(days=1)


def _busy_between(t0: datetime, t1: datetime) -> list[BusyInterval]:
    return [b for g in _cal().list(t0, t1) if (b := to_busy(g))]


def _slot_dict(s: datetime, e: datetime, tz: str) -> dict:
    z = ZoneInfo(tz)
    return {"start": s.astimezone(z).isoformat(), "end": e.astimezone(z).isoformat(), "label": fmt_range(s, e, tz)}


def _suggestions(start: datetime, end: datetime, busy: list[BusyInterval], tz: str, exclude: str | None) -> list[dict]:
    s = get_settings()
    now = datetime.now(timezone.utc)
    common = dict(work_start=s.work_start, work_end=s.work_end, exclude_event_id=exclude, not_before=now)
    slots = suggest_slots(start, end, busy, tz, count=3, **common)
    if len(slots) < 2:  # same day is full -> also offer next day
        nxt = start.astimezone(ZoneInfo(tz)).date() + timedelta(days=1)
        d0, d1 = _day_bounds(datetime(nxt.year, nxt.month, nxt.day, 12, tzinfo=ZoneInfo(tz)), tz)
        more_busy = _busy_between(d0, d1)
        slots += suggest_slots(start, end, more_busy, tz, count=3 - len(slots), day=nxt, **common)
    return [_slot_dict(a, b, tz) for a, b in slots]


def _check(start: datetime, end: datetime, tz: str, user: User, title: str, exclude: str | None, action: str):
    d0, d1 = _day_bounds(start, tz)
    busy = _busy_between(min(start, d0), max(end, d1))
    conflicts = find_conflicts(start, end, busy, exclude_event_id=exclude)
    if not conflicts:
        return
    first = conflicts[0]
    who = "your own" if first.owner_email == user.email else f"{first.owner_name}'s"
    message = (
        f"That time slot overlaps with {who} booking \"{first.title}\" "
        f"({fmt_range(first.start, first.end, tz)})."
        + (f" (+{len(conflicts) - 1} more)" if len(conflicts) > 1 else "")
    )
    detail = {
        "error": "conflict",
        "message": message,
        "requested": _slot_dict(start, end, tz) | {"title": title},
        "conflicts": [
            {
                "event_id": c.event_id, "title": c.title, "owner_email": c.owner_email,
                "owner_name": c.owner_name, **_slot_dict(c.start, c.end, tz),
            }
            for c in conflicts
        ],
        "suggestions": _suggestions(start, end, busy, tz, exclude),
    }
    get_store().log_conflict({
        "action": action, "requested_by": user.email, "via": user.via, "title": title,
        "requested_start": start, "requested_end": end, "timezone": tz,
        "conflicting_event_ids": [c.event_id for c in conflicts],
        "conflicting_owners": sorted({c.owner_email for c in conflicts}),
        "suggestions": [x["start"] for x in detail["suggestions"]],
    })
    raise ConflictError(detail)


def _google_call(fn, *a):
    """Run a Google Calendar call, translating auth/API failures into clean
    HTTP errors. Messages never include tokens, client secrets or URLs."""
    from google.auth.exceptions import RefreshError, TransportError
    from googleapiclient.errors import HttpError

    try:
        return fn(*a)
    except RefreshError as e:
        info = e.args[1] if len(e.args) > 1 and isinstance(e.args[1], dict) else {}
        code = info.get("error") or "refresh_failed"
        log.error("Google OAuth refresh failed: %s", code)
        raise HTTPException(
            502,
            f"Google Calendar authentication failed ({code}). The server's OAuth client or "
            "refresh token is invalid or revoked; run backend/scripts/check_google.py.",
        )
    except TransportError:
        log.error("Google OAuth transport error")
        raise HTTPException(502, "Could not reach Google to authenticate. Try again shortly.")
    except HttpError as e:
        status = getattr(e.resp, "status", 500)
        if status in (404, 410):
            raise HTTPException(404, "Event not found")
        reason = (e.reason or "").strip() or "unknown error"
        log.error("Google Calendar API error %s: %s", status, reason)
        raise HTTPException(502, f"Google Calendar API error {status}: {reason}")
    except OSError as e:  # ssl.SSLError, socket timeouts, connection resets
        log.error("Network error talking to Google: %s", type(e).__name__)
        raise HTTPException(502, "Network error talking to Google Calendar. Please retry.")


class _SafeCalendar:
    """Proxy over the calendar client: every method goes through _google_call."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        fn = getattr(self._inner, name)
        return lambda *a: _google_call(fn, *a)


def _cal() -> _SafeCalendar:
    return _SafeCalendar(get_calendar())


# ---------------------------------------------------------------- public API
def list_events(t0: datetime, t1: datetime, q: str | None = None) -> list[EventOut]:
    return [to_out(g) for g in _cal().list(t0, t1, q) if g.get("status") != "cancelled"]


def create_event(p: EventCreate, user: User) -> EventOut:
    start, end = ensure_aware(p.start, p.timezone), ensure_aware(p.end, p.timezone)
    if end <= start:
        raise HTTPException(422, "end must be after start")
    if not p.allow_conflict:
        _check(start, end, p.timezone, user, p.title, None, "create")
    z = ZoneInfo(p.timezone)
    body = {
        "summary": p.title,
        "description": p.description,
        "start": {"dateTime": start.astimezone(z).isoformat(), "timeZone": p.timezone},
        "end": {"dateTime": end.astimezone(z).isoformat(), "timeZone": p.timezone},
        "extendedProperties": {"private": {
            "owner_email": user.email, "owner_name": user.name,
            "source": user.via, "last_modified_by": user.email,
        }},
    }
    g = _cal().insert(body)
    store = get_store()
    store.upsert_meta(g["id"], {
        "title": p.title, "owner_email": user.email, "owner_name": user.name, "source": user.via,
        "start": start, "end": end, "timezone": p.timezone,
    })
    store.log_action({"action": "create", "event_id": g["id"], "by": user.email, "via": user.via})
    return to_out(g)


def update_event(event_id: str, p: EventUpdate, user: User) -> EventOut:
    g = _cal().get(event_id)
    if g.get("status") == "cancelled":
        raise HTTPException(404, "Event not found")
    cur = to_out(g)
    tz = p.timezone or cur.timezone or get_settings().default_tz

    body: dict = {}
    if p.title is not None:
        body["summary"] = p.title
    if p.description is not None:
        body["description"] = p.description

    if p.start is not None or p.end is not None or p.timezone is not None:
        if cur.all_day and (p.start is None or p.end is None):
            raise HTTPException(422, "Converting an all-day event needs both start and end")
        duration = (cur.end - cur.start) if cur.start and cur.end else timedelta(hours=1)
        start = ensure_aware(p.start, tz) if p.start is not None else cur.start
        if p.end is not None:
            end = ensure_aware(p.end, tz)
        elif p.start is not None:
            end = start + duration  # moving an event keeps its length
        else:
            end = cur.end
        if end <= start:
            raise HTTPException(422, "end must be after start")
        if not p.allow_conflict:
            _check(start, end, tz, user, p.title or cur.title, event_id, "update")
        z = ZoneInfo(tz)
        body["start"] = {"dateTime": start.astimezone(z).isoformat(), "timeZone": tz}
        body["end"] = {"dateTime": end.astimezone(z).isoformat(), "timeZone": tz}

    priv = dict((g.get("extendedProperties") or {}).get("private") or {})
    priv.setdefault("owner_email", cur.owner_email)
    priv.setdefault("owner_name", cur.owner_name)
    priv["last_modified_by"] = user.email
    body["extendedProperties"] = {"private": priv}

    g2 = _cal().patch(event_id, body)
    out = to_out(g2)
    store = get_store()
    store.upsert_meta(event_id, {"title": out.title, "start": out.start, "end": out.end, "last_modified_by": user.email})
    store.log_action({"action": "update", "event_id": event_id, "by": user.email, "via": user.via, "changes": sorted(body)})
    return out


def delete_event(event_id: str, user: User) -> dict:
    _cal().delete(event_id)
    store = get_store()
    store.mark_deleted(event_id, user.email)
    store.log_action({"action": "delete", "event_id": event_id, "by": user.email, "via": user.via})
    return {"deleted": True, "id": event_id}


def free_slots(day: date, duration_minutes: int, tz: str) -> list[dict]:
    s = get_settings()
    z = ZoneInfo(tz)
    d0 = datetime(day.year, day.month, day.day, tzinfo=z)
    busy = _busy_between(d0, d0 + timedelta(days=1))
    open_ = datetime.combine(day, s.work_start, tzinfo=z)
    slots = suggest_slots(
        open_, open_ + timedelta(minutes=duration_minutes), busy, tz, count=100,
        work_start=s.work_start, work_end=s.work_end, not_before=datetime.now(timezone.utc),
    )
    return [_slot_dict(a, b, tz) for a, b in slots]
