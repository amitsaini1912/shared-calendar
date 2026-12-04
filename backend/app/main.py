from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import service
from .auth import User, current_user
from .config import get_settings
from .db import get_store
from .schemas import EventCreate, EventOut, EventUpdate

app = FastAPI(title="Shared Calendar API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(service.ConflictError)
async def _conflict(_: Request, exc: service.ConflictError):
    return JSONResponse(status_code=409, content=exc.detail)


def _tz(tz: str | None) -> str:
    tz = tz or get_settings().default_tz
    try:
        ZoneInfo(tz)
    except Exception:
        raise HTTPException(422, f"Unknown timezone {tz!r}")
    return tz


def _aware(dt: datetime | None, tz: str) -> datetime | None:
    return dt.replace(tzinfo=ZoneInfo(tz)) if dt is not None and dt.tzinfo is None else dt


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}


@app.get("/me")
def me(user: User = Depends(current_user)):
    return {"email": user.email, "name": user.name, "via": user.via}


@app.get("/events", response_model=list[EventOut])
def get_events(
    start: datetime | None = None,
    end: datetime | None = None,
    q: str | None = Query(default=None, description="Free-text search (title/description)"),
    tz: str | None = None,
    user: User = Depends(current_user),
):
    tz = _tz(tz)
    now = datetime.now(ZoneInfo(tz))
    start = _aware(start, tz) or (now - timedelta(days=7))
    end = _aware(end, tz) or (now + timedelta(days=30))
    if end <= start:
        raise HTTPException(422, "end must be after start")
    return service.list_events(start, end, q)


@app.post("/events", response_model=EventOut, status_code=201)
def post_event(body: EventCreate, user: User = Depends(current_user)):
    return service.create_event(body, user)


@app.patch("/events/{event_id}", response_model=EventOut)
def patch_event(event_id: str, body: EventUpdate, user: User = Depends(current_user)):
    return service.update_event(event_id, body, user)


@app.delete("/events/{event_id}")
def delete_event(event_id: str, user: User = Depends(current_user)):
    return service.delete_event(event_id, user)


@app.get("/availability")
def availability(
    day: date,
    duration_minutes: int = Query(60, ge=5, le=600),
    tz: str | None = None,
    user: User = Depends(current_user),
):
    tz = _tz(tz)
    s = get_settings()
    return {
        "date": day.isoformat(), "timezone": tz, "duration_minutes": duration_minutes,
        "working_hours": f"{s.work_start:%H:%M}-{s.work_end:%H:%M}",
        "free_slots": service.free_slots(day, duration_minutes, tz),
    }


@app.get("/conflicts/logs")
def conflict_logs(limit: int = Query(20, le=100), user: User = Depends(current_user)):
    return get_store().recent_conflicts(limit)
