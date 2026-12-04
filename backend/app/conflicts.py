"""Pure, timezone-aware conflict detection and free-slot suggestion.

No I/O here so it is fully unit-testable.

Rules
-----
* Intervals are half-open: [start, end). So 14:00-15:00 and 15:00-16:00 do NOT conflict.
* All comparisons are done on timezone-aware datetimes (UTC instants), so
  10:00 IST and 04:30 UTC are recognised as the same moment.
* Suggestions are searched on the same local day (in the requester's timezone),
  inside working hours, on a fixed grid, nearest to the requested start first.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class BusyInterval:
    start: datetime
    end: datetime
    event_id: str = ""
    title: str = ""
    owner_email: str = ""
    owner_name: str = ""
    extra: dict = field(default_factory=dict, compare=False, hash=False)


def ensure_aware(dt: datetime, tz: str | ZoneInfo) -> datetime:
    """Attach tz to naive datetimes; leave aware ones untouched."""
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)
    return dt.replace(tzinfo=zone) if dt.tzinfo is None else dt


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """Half-open overlap test. Back-to-back intervals do not overlap."""
    return a_start < b_end and b_start < a_end


def find_conflicts(
    start: datetime,
    end: datetime,
    busy: list[BusyInterval],
    exclude_event_id: str | None = None,
) -> list[BusyInterval]:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be timezone-aware")
    if end <= start:
        raise ValueError("end must be after start")
    return sorted(
        (
            b
            for b in busy
            if b.event_id != exclude_event_id and overlaps(start, end, b.start, b.end)
        ),
        key=lambda b: b.start,
    )


def suggest_slots(
    start: datetime,
    end: datetime,
    busy: list[BusyInterval],
    tz: str,
    *,
    count: int = 3,
    work_start: time = time(9, 0),
    work_end: time = time(18, 0),
    step_minutes: int = 30,
    exclude_event_id: str | None = None,
    not_before: datetime | None = None,
    day: date | None = None,
) -> list[tuple[datetime, datetime]]:
    """Return up to `count` free (start, end) slots of the same duration.

    Slots are on `day` (default: the local day of `start` in `tz`), within
    working hours, and ordered by closeness to the requested start.
    """
    zone = ZoneInfo(tz)
    duration = end - start
    if duration <= timedelta(0):
        raise ValueError("end must be after start")
    local_day = day or start.astimezone(zone).date()
    day_open = datetime.combine(local_day, work_start, tzinfo=zone)
    day_close = datetime.combine(local_day, work_end, tzinfo=zone)

    relevant = [
        b for b in busy if b.event_id != exclude_event_id and overlaps(day_open, day_close, b.start, b.end)
    ]

    candidates: list[tuple[datetime, datetime]] = []
    step = timedelta(minutes=step_minutes)
    t = day_open
    while t + duration <= day_close:
        slot_end = t + duration
        if not_before is not None and t < not_before:
            t += step
            continue
        if not any(overlaps(t, slot_end, b.start, b.end) for b in relevant):
            candidates.append((t, slot_end))
        t += step

    # nearest first; on equal distance prefer the later slot (people usually push meetings back)
    candidates.sort(key=lambda s: (abs((s[0] - start).total_seconds()), s[0] < start, s[0]))
    return sorted(candidates[:count], key=lambda s: s[0])
