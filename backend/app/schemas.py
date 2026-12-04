from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator


def _valid_tz(v: str | None) -> str | None:
    if v is None:
        return v
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unknown IANA timezone: {v!r} (use e.g. 'Asia/Kolkata', 'UTC')")
    return v


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    # Naive datetimes are interpreted in `timezone`; aware ones are used as-is.
    start: datetime
    end: datetime
    timezone: str = "Asia/Kolkata"
    description: str | None = Field(default=None, max_length=4000)
    allow_conflict: bool = False

    _tz = field_validator("timezone")(_valid_tz)

    @model_validator(mode="after")
    def _order(self):
        s, e = self.start, self.end
        if (s.tzinfo is None) == (e.tzinfo is None) and e <= s:
            raise ValueError("end must be after start")
        return self


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start: datetime | None = None
    end: datetime | None = None
    timezone: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    allow_conflict: bool = False

    _tz = field_validator("timezone")(_valid_tz)


class Slot(BaseModel):
    start: datetime
    end: datetime
    label: str


class ConflictInfo(BaseModel):
    event_id: str
    title: str
    owner_email: str
    owner_name: str
    start: datetime
    end: datetime
    label: str


class EventOut(BaseModel):
    id: str
    title: str
    description: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    all_day: bool = False
    timezone: str | None = None
    owner_email: str
    owner_name: str
    last_modified_by: str | None = None
    source: str
    html_link: str | None = None
    updated: str | None = None
