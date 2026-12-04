import os
from dataclasses import dataclass
from datetime import time
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def _parse_time(value: str, default: time) -> time:
    try:
        h, m = value.split(":")
        return time(int(h), int(m))
    except Exception:
        return default


@dataclass(frozen=True)
class Settings:
    calendar_id: str
    google_client_id: str | None
    google_client_secret: str | None
    google_refresh_token: str | None
    mongodb_uri: str | None
    mongodb_db: str
    frontend_service_key: str | None
    allowed_emails: frozenset[str]
    api_keys: dict  # key -> {"email": ..., "name": ...}
    default_tz: str
    work_start: time
    work_end: time
    cors_origins: list[str]

    def display_name(self, email: str, fallback: str) -> str:
        """Configured name (from API_KEYS) for a known email, so a user is
        named the same in the web app, via Claude and on old events."""
        for info in self.api_keys.values():
            if info["email"] == email.lower():
                return info["name"]
        return fallback


def _load_api_keys() -> dict:
    """API_KEYS="key1|alice@gmail.com|Alice,key2|bob@gmail.com|Bob" """
    out = {}
    for entry in filter(None, (e.strip() for e in os.getenv("API_KEYS", "").split(","))):
        parts = entry.split("|")
        if len(parts) >= 2:
            out[parts[0]] = {"email": parts[1].lower(), "name": parts[2] if len(parts) > 2 else parts[1]}
    return out


@lru_cache
def get_settings() -> Settings:
    return Settings(
        calendar_id=os.getenv("GOOGLE_CALENDAR_ID", ""),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID") or None,
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET") or None,
        google_refresh_token=os.getenv("GOOGLE_REFRESH_TOKEN") or None,
        mongodb_uri=os.getenv("MONGODB_URI") or None,
        mongodb_db=os.getenv("MONGODB_DB", "shared_calendar"),
        frontend_service_key=os.getenv("FRONTEND_SERVICE_KEY") or None,
        allowed_emails=frozenset(
            e.strip().lower() for e in os.getenv("ALLOWED_EMAILS", "").split(",") if e.strip()
        ),
        api_keys=_load_api_keys(),
        default_tz=os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata"),
        work_start=_parse_time(os.getenv("WORK_START", "09:00"), time(9)),
        work_end=_parse_time(os.getenv("WORK_END", "18:00"), time(18)),
        cors_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()],
    )
